"""
core/pilot_safety.py — Emergency Stop Kill-Switch, User Override & Action Safety Gate.

Provides multi-layer desktop automation protection for SHAVIS:
  1. PilotGuard:
     - Pressing Esc twice within 1.0s immediately stops any running desktop task.
     - Moving the physical mouse significantly away from the agent's pointer or
       clicking a mouse button pauses automation and yields control back cleanly.
  2. Tiered Safety Gate (`evaluate_action_safety`):
     - HARD DENY: Destructive obfuscated shell text (`rm -rf`, `format C:`,
       `diskpart`, `vssadmin delete`, `powershell -enc`, `cipher /w`, `reg delete`).
     - PASSWORD SHIELD: Blocks capturing/typing secrets when focused input or
       target element is flagged `secret=True` / Windows UIA `IsPassword`.
     - CONFIRM: Prompts the user (via `core.confirm.request`) before irreversible
       actions (delete/remove/send/submit/pay/checkout/transfer/shift+delete).
"""
from __future__ import annotations

import platform
import re
import threading
import time
from typing import Any

_OS = platform.system()

_DENY_TEXT = re.compile(
    r"(rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|\bsudo\b|\bmkfs\b|\bdd\s+if=|:\(\)\s*\{|"
    r"curl[^|]*\|\s*(ba|z)?sh|wget[^|]*\|\s*(ba|z)?sh|\bdiskutil\s+erase|csrutil\s+disable)",
    re.I,
)

_WINDOWS_DENY_TEXT = re.compile(
    r"""(?:^|[;&|({'\r\n"]|\b(?:cmd|powershell|pwsh)(?:\.exe)?\s+(?:[/-]\w+\s+)*)\s*
        @?(?:(?:[a-z]:)?[\\/\w.-]*[\\/])?
        (?:
            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|
               remove-item|clear-disk|initialize-disk|format-volume|remove-partition|
               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)
               (?:\.exe)?(?=[\s/;"']|$)
          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)
          | sc(?:\.exe)?\s+delete\b
          | reg(?:\.exe)?\s+(?:delete|import|restore)\b
          | vssadmin(?:\.exe)?\s+delete\b
          | (?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-e(?:nc(?:odedcommand)?)?\s
        )""",
    re.I | re.X,
)

_RISKY_LABEL_RE = re.compile(
    r"\b(delete|erase|destroy|permanently|purge|empty trash|uninstall|reset all|"
    r"pay now|checkout|purchase|buy now|place order|transfer money|wire|send email|submit payment)\b",
    re.I,
)


def normalize_for_deny(text: str) -> str:
    """Strip common shell obfuscation before pattern checking."""
    out = re.sub(r"\$\{IFS\}|\$IFS", " ", text or "")
    return re.sub(r"\\(?=[A-Za-z0-9])", "", out)


def focused_is_password() -> bool:
    """Best-effort check whether the currently focused Windows UIA element is a password box."""
    if _OS != "Windows":
        return False
    try:
        from pywinauto import Desktop
        focused = Desktop(backend="uia").top_window()
        elem = focused.element_info
        ctrl = getattr(elem, "element", None)
        if ctrl is not None and bool(getattr(ctrl, "CurrentIsPassword", 0)):
            return True
    except Exception:
        pass
    try:
        import comtypes.client  # noqa: F401
        from pywinauto.uia_defines import IUIA
        el = IUIA().iuia.GetFocusedElement()
        if el is not None and bool(el.CurrentIsPassword):
            return True
    except Exception:
        pass
    return False


def mouse_duration_for_speed(speed: str | None) -> float:
    sp = str(speed or "normal").strip().lower()
    return {"slow": 0.45, "normal": 0.18, "fast": 0.04}.get(sp, 0.18)


def evaluate_action_safety(
    action: str,
    *,
    text: str = "",
    keys: str = "",
    target_label: str = "",
    element: Any = None,
    confirmations: bool = True,
    password_shield: bool = True,
    confirm_title: str = "",
) -> tuple[str, str]:
    """
    Evaluate an upcoming desktop action.
    Returns (verdict, reason) where verdict is 'allow', 'confirm', or 'deny'.
    """
    act = (action or "").lower().strip()
    norm_text = normalize_for_deny(text)

    if norm_text and (_DENY_TEXT.search(norm_text) or (_OS == "Windows" and _WINDOWS_DENY_TEXT.search(norm_text))):
        return "deny", "Blocked potentially destructive shell command."

    if password_shield and act in ("type", "smart_type", "set_value", "paste", "read_field"):
        if getattr(element, "secret", False) or focused_is_password():
            return "deny", "Password Shield: blocked automated text input/reading on a password field."

    if not confirmations:
        return "allow", ""

    combo_low = re.sub(r"\s+", "", (keys or "").lower())
    if combo_low in ("shift+delete", "shift+del", "cmd+shift+delete"):
        return "confirm", f"Confirm permanent delete hotkey ({keys})?"

    combined_label = " ".join(
        p for p in [target_label, getattr(element, "name", "") or "", confirm_title] if p
    ).strip()
    if act in ("click", "double_click", "press", "invoke", "set_value", "act_element") and _RISKY_LABEL_RE.search(combined_label):
        return "confirm", f"Confirm high-stakes action on '{combined_label[:70]}'?"

    if act in ("type", "smart_type", "set_value") and ("\n" in (text or "") or "\r" in (text or "")):
        return "confirm", "Typed text contains a newline (Enter) which may submit or send immediately. Confirm?"

    return "allow", ""


def request_user_confirmation(title: str, detail: str, timeout_s: float = 30.0, guard=None) -> bool:
    """
    Wait synchronously inside a multi-step pilot loop for SHAVIS's HUD Confirm banner.
    Immediately returns False when headless (_show_cb unbound) or cancelled/stopped.
    """
    try:
        from core import confirm
        done_ev = threading.Event()
        state = {"ok": False}

        def _on_yes() -> str:
            state["ok"] = True
            done_ev.set()
            return "Confirmed."

        def _on_no() -> None:
            state["ok"] = False
            done_ev.set()

        msg = confirm.request(
            key=f"pilot_{int(time.monotonic() * 1000)}",
            title=title[:80],
            detail=detail[:240],
            run=_on_yes,
            on_cancel=_on_no,
        )
        if "[CONFIRMATION_PENDING]" not in msg:
            return False

        deadline = time.monotonic() + max(2.0, timeout_s)
        while time.monotonic() < deadline:
            if done_ev.is_set():
                return state["ok"]
            if guard is not None and getattr(guard, "stopped", False):
                try:
                    confirm.withdraw()
                except Exception:
                    pass
                return False
            time.sleep(0.15)
        try:
            confirm.withdraw()
        except Exception:
            pass
        return False
    except Exception:
        return False


def defer_action_for_confirmation(
    key: str,
    title: str,
    detail: str,
    action_fn,
    player=None,
) -> str:
    """Park a single-step risky action behind SHAVIS's non-blocking ConfirmBanner."""
    from core import confirm

    def _report(res: str) -> None:
        if player is not None:
            fn = getattr(player, "write_log", None)
            if callable(fn):
                try:
                    fn(f"SYS: {res}")
                except Exception:
                    pass

    return confirm.request(key=key, title=title[:80], detail=detail[:240], run=action_fn, report=_report)


class PilotGuard:
    """
    Active-session kill-switch (Esc x2 in 1.0s) and user pointer/keyboard take-over guard.
    Uses lightweight polling so desktop hooks never lag the system cursor.
    """

    def __init__(self, *, double_esc_stop: bool = True, pause_on_user_input: bool = True):
        self.double_esc_stop = bool(double_esc_stop)
        self.pause_on_user_input = bool(pause_on_user_input)
        self._stopped = threading.Event()
        self._paused = threading.Event()
        self.stop_reason: str = ""
        self.pause_reason: str = ""

        self._last_esc_ts: float | None = None
        self._esc_was_down = False
        self._agent_acting = False
        self._expected_pos: tuple[int, int] | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        if _OS != "Windows":
            return
        self._stopped.clear()
        self._paused.clear()
        self.stop_reason = ""
        self.pause_reason = ""
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="SIPilotGuard")
        self._thread.start()

    def stop(self) -> None:
        self._stopped.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None

    def trigger_stop(self, reason: str = "Stopped by user") -> None:
        self.stop_reason = reason
        self._stopped.set()

    def resume(self) -> None:
        self.pause_reason = ""
        self._paused.clear()
        with self._lock:
            self._expected_pos = _cursor_pos()

    def mark_agent_action(self, active: bool) -> None:
        with self._lock:
            self._agent_acting = active
            self._expected_pos = _cursor_pos()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def _poll_loop(self) -> None:
        import ctypes
        user32 = ctypes.windll.user32
        VK_ESCAPE = 0x1B
        VK_LBUTTON = 0x01
        VK_RBUTTON = 0x02

        with self._lock:
            self._expected_pos = _cursor_pos()

        while not self._stopped.is_set():
            try:
                now = time.monotonic()
                if self.double_esc_stop:
                    esc_down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
                    if esc_down and not self._esc_was_down:
                        if self._last_esc_ts is not None and (now - self._last_esc_ts) <= 1.0:
                            self.trigger_stop("Emergency stop: Esc pressed twice")
                            break
                        self._last_esc_ts = now
                    self._esc_was_down = esc_down

                if self.pause_on_user_input and not self._paused.is_set():
                    with self._lock:
                        acting = self._agent_acting
                        exp = self._expected_pos
                    if not acting and exp is not None:
                        cur = _cursor_pos()
                        if cur is not None:
                            dx = abs(cur[0] - exp[0])
                            dy = abs(cur[1] - exp[1])
                            lclick = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
                            rclick = bool(user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
                            if (dx > 40 or dy > 40) or lclick or rclick:
                                self.pause_reason = "User moved mouse or clicked — yielded control"
                                self._paused.set()
            except Exception:
                pass
            time.sleep(0.035)


def _cursor_pos() -> tuple[int, int] | None:
    if _OS != "Windows":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return int(pt.x), int(pt.y)
    except Exception:
        return None
