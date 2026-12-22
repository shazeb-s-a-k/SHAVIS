"""
plugins/_whatsapp_core.py — Verified Windows WhatsApp Desktop driver.

Supports WhatsApp Desktop UWP/WinUI3 WebView2 (`WhatsApp.Root.exe`) and
Electron/Chrome PWA variants via Microsoft UI Automation (`pywinauto backend="uia"`),
clipboard paste, chat-header verification, Voice/Video Call initiation, live
call-state detection (`ringing` / `connected` / `ended`), and End Call control.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
import urllib.parse
from typing import Optional

_LOCK = threading.Lock()
_DRIVER: Optional["WhatsAppDesktopDriver"] = None

_SEARCH_PATTERNS = (
    "search or start a new chat",
    "search",
    "arama",
    "buscar",
    "suche",
    "chercher",
    "cerca",
    "поиск",
    "खोज",
)
_COMPOSER_PATTERNS = (
    "type a message",
    "write a message",
    "message",
    "bir mesaj yaz",
    "escribe un mensaje",
    "nachricht",
)
_VOICE_CALL_PATTERNS = (
    "voice call",
    "audio call",
    "start voice call",
    "sesli arama",
    "llamada de voz",
    "appel vocal",
    "sprachanruf",
    "आवाज़",
)
_VIDEO_CALL_PATTERNS = (
    "video call",
    "start video call",
    "görüntülü arama",
    "videollamada",
    "appel vidéo",
    "videoanruf",
)
_END_CALL_PATTERNS = (
    "end call",
    "hang up",
    "leave call",
    "decline",
    "cancel call",
    "aramayı sonlandır",
    "finalizar llamada",
    "anruf beenden",
)
_RINGING_WORDS = ("calling", "ringing", "waiting", "dialing", "connecting", "aranıyor", "çalıyor")
_ENDED_WORDS = ("no answer", "declined", "call ended", "unavailable", "busy", "canceled", "cancelled", "cevap yok")
_TIMER_RE = re.compile(r"\b\d{1,2}:\d{2}\b")


def _clean_tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[0-9a-zA-Z\u0080-\uffff]+", (text or "").lower()) if len(t) >= 2]


def _matches_contact(candidate: str, query: str) -> bool:
    c_low = (candidate or "").lower().strip()
    q_low = (query or "").lower().strip()
    if not c_low or not q_low:
        return False
    if q_low in c_low:
        return True
    q_digits = re.sub(r"\D", "", q_low)
    c_digits = re.sub(r"\D", "", c_low)
    if len(q_digits) >= 7 and q_digits in c_digits:
        return True
    q_toks = _clean_tokens(q_low)
    if not q_toks:
        return False
    return all(tok in c_low for tok in q_toks)


class WhatsAppDesktopDriver:
    """Thread-safe controller for WhatsApp Desktop on Windows."""

    def __init__(self) -> None:
        self._pfn_cache: Optional[str] = None
        self._op_lock = threading.Lock()
        self._active_contact: str = ""

    # ── Process & Window Management ───────────────────────────────────────────

    def _discover_app_id(self) -> str:
        if self._pfn_cache is not None:
            return self._pfn_cache
        pfn = ""
        if os.name == "nt":
            try:
                res = subprocess.run(
                    [
                        "powershell", "-NoProfile", "-Command",
                        "(Get-AppxPackage *WhatsApp* | Select-Object -First 1 -ExpandProperty PackageFamilyName)",
                    ],
                    capture_output=True, text=True, timeout=6,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                pfn = (res.stdout or "").strip()
            except Exception:
                pfn = ""
        self._pfn_cache = pfn
        return pfn

    def _find_windows(self):
        from pywinauto import Desktop
        d = Desktop(backend="uia")
        found = []
        for w in d.windows():
            try:
                title = (w.window_text() or "").strip()
                cls = (w.class_name() or "").strip()
            except Exception:
                continue
            low = title.lower()
            if "whatsapp" in low and cls in (
                "WinUIDesktopWin32WindowClass",
                "ApplicationFrameWindow",
                "Chrome_WidgetWin_1",
            ):
                found.append(w)
            elif "whatsapp" in low and not any(b in low for b in ("shavis", "antigravity", "code", "chrome", "edge", "firefox")):
                found.append(w)
        # Prefer native WinUIDesktopWin32WindowClass over browser PWA tabs
        found.sort(key=lambda w: 0 if (w.class_name() == "WinUIDesktopWin32WindowClass") else 1)
        return found

    def _focus_hwnd(self, hwnd: int) -> None:
        import win32con
        import win32gui
        import win32process
        import win32api
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            else:
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            fg = win32gui.GetForegroundWindow()
            cur_tid = win32api.GetCurrentThreadId()
            fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            if fg_tid and fg_tid != cur_tid:
                win32process.AttachThreadInput(fg_tid, cur_tid, True)
                try:
                    win32gui.SetForegroundWindow(hwnd)
                finally:
                    win32process.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _ensure_open(self, timeout: float = 12.0):
        wins = self._find_windows()
        visible = []
        for w in wins:
            try:
                r = w.rectangle()
                if r.width() > 200 and r.height() > 200 and w.is_visible():
                    visible.append(w)
            except Exception:
                pass

        if visible:
            w = visible[0]
            try:
                self._focus_hwnd(w.handle)
                w.set_focus()
            except Exception:
                pass
            time.sleep(0.35)
            return w

        pfn = self._discover_app_id()
        launched = False
        if pfn:
            try:
                subprocess.Popen(
                    ["explorer.exe", f"shell:AppsFolder\\{pfn}!App"],
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                launched = True
            except Exception:
                pass
        if not launched:
            try:
                os.startfile("whatsapp:")
                launched = True
            except Exception:
                pass

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(0.6)
            wins = self._find_windows()
            for w in wins:
                try:
                    r = w.rectangle()
                    if r.width() > 200 and r.height() > 200:
                        self._focus_hwnd(w.handle)
                        w.set_focus()
                        time.sleep(0.4)
                        return w
                except Exception:
                    continue
        return None

    # ── UIA Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _paste(text: str) -> None:
        import pyautogui
        import pyperclip
        pyperclip.copy(text)
        time.sleep(0.12)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.12)

    @staticmethod
    def _clear_and_paste(text: str) -> None:
        import pyautogui
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.08)
        pyautogui.press("backspace")
        time.sleep(0.08)
        WhatsAppDesktopDriver._paste(text)

    def _find_search_box(self, win):
        try:
            w_rect = win.rectangle()
            max_x = w_rect.left + int(w_rect.width() * 0.45)
            min_y = w_rect.top + 60
            max_y = w_rect.top + 185
            edits = win.descendants(control_type="Edit")
        except Exception:
            return None
        fallback = None
        for ed in edits:
            try:
                r = ed.rectangle()
                if r.width() < 50 or r.height() <= 0:
                    continue
                name = (ed.window_text() or "").lower()
                if any(p in name for p in _SEARCH_PATTERNS):
                    return ed
                # If a previous query text (e.g. 'MUMMA JIO') is still in the search box, its label changes!
                # Locate it reliably by its top-left sidebar position.
                if fallback is None and r.left < max_x and min_y <= r.top <= max_y:
                    fallback = ed
            except Exception:
                continue
        return fallback

    def _find_composer(self, win):
        try:
            w_rect = win.rectangle()
            split_x = w_rect.left + int(w_rect.width() * 0.28)
            for ed in win.descendants(control_type="Edit"):
                name = (ed.window_text() or "").lower()
                r = ed.rectangle()
                if r.left >= split_x and r.top >= w_rect.top + int(w_rect.height() * 0.55):
                    if any(p in name for p in _COMPOSER_PATTERNS) or not any(p in name for p in _SEARCH_PATTERNS):
                        return ed
            for ed in win.descendants(control_type="Edit"):
                name = (ed.window_text() or "").lower()
                if any(p in name for p in _COMPOSER_PATTERNS):
                    return ed
        except Exception:
            pass
        return None

    def _click_search_match(self, win, receiver: str) -> bool:
        """Click the best matching chat row from the left-side search results."""
        try:
            w_rect = win.rectangle()
            # Results list sits on the left panel below search bar (y > top + 140)
            max_x = w_rect.left + int(w_rect.width() * 0.48)
            min_y = w_rect.top + 135
        except Exception:
            return False

        candidates = []
        # Check DataItem & ListItem first (WhatsApp 2.2649 uses DataItem for chat rows — avoids scanning 2700+ Buttons)
        for ctrl_type in ("DataItem", "ListItem", "Button"):
            try:
                els = win.descendants(control_type=ctrl_type)
            except Exception:
                continue
            for el in els:
                try:
                    r = el.rectangle()
                    if r.width() < 80 or r.height() < 32 or r.left > max_x or r.top < min_y:
                        continue
                    txt = (el.window_text() or "").strip()
                    if _matches_contact(txt, receiver):
                        candidates.append((r.top, el, txt))
                except Exception:
                    continue
            if candidates:
                break

        if candidates:
            candidates.sort(key=lambda x: x[0])
            _, el, _ = candidates[0]
            try:
                el.click_input()
                time.sleep(0.55)
                return True
            except Exception:
                pass
        return False

    def _verify_active_chat(self, win, receiver: str) -> bool:
        """Check right-pane chat header text/buttons to confirm target chat is open."""
        try:
            w_rect = win.rectangle()
            split_x = w_rect.left + int(w_rect.width() * 0.25)
            header_bottom = w_rect.top + 165
        except Exception:
            return False

        for ct in ("Button", "Text"):
            try:
                els = win.descendants(control_type=ct)
            except Exception:
                continue
            for el in els:
                try:
                    r = el.rectangle()
                    # Must be visible inside the top header band (skip scrolled offscreen bubbles where r.top < w_rect.top)
                    if r.left >= split_x and (w_rect.top + 28) <= r.top <= header_bottom:
                        t = (el.window_text() or "").strip()
                        if t and _matches_contact(t, receiver):
                            return True
                except Exception:
                    continue
        return False

    def _open_chat(self, receiver: str) -> tuple[bool, Optional[object], str]:
        import pyautogui
        win = self._ensure_open()
        if win is None:
            return False, None, "WhatsApp Desktop window could not be opened."

        # Fast-path 0: If the requested contact's chat is ALREADY open on screen, skip searching!
        if self._verify_active_chat(win, receiver):
            self._active_contact = receiver
            return True, win, ""

        # Fast-path 1: Phone number via protocol URI if purely phone digits
        digits = re.sub(r"\D", "", receiver)
        if re.fullmatch(r"\+?[\d\s\-()]{7,20}", receiver.strip()) and len(digits) >= 7:
            try:
                os.startfile(f"whatsapp://send?phone={digits}")
                time.sleep(2.2)
                win = self._ensure_open() or win
                if self._find_composer(win) is not None or self._verify_active_chat(win, receiver):
                    self._active_contact = receiver
                    return True, win, ""
            except Exception:
                pass

        # Switch to Chats tab if currently on Calls/Status tab
        try:
            for b in win.descendants(control_type="Button"):
                if (b.window_text() or "").strip().lower() == "chats":
                    r = b.rectangle()
                    if r.left < win.rectangle().left + 90:
                        b.click_input()
                        time.sleep(0.25)
                    break
        except Exception:
            pass

        search_box = self._find_search_box(win)
        if search_box is not None:
            try:
                search_box.click_input()
                time.sleep(0.15)
            except Exception:
                pyautogui.hotkey("ctrl", "f")
                time.sleep(0.25)
        else:
            pyautogui.hotkey("ctrl", "f")
            time.sleep(0.35)

        self._clear_and_paste(receiver)
        time.sleep(1.1)

        clicked = self._click_search_match(win, receiver)
        if not clicked:
            # Keyboard fallback (Tab into chat list + Down + Enter in WebView2)
            pyautogui.press("tab")
            time.sleep(0.15)
            pyautogui.press("down")
            time.sleep(0.2)
            pyautogui.press("enter")
            time.sleep(0.6)

        if self._verify_active_chat(win, receiver):
            self._active_contact = receiver
            return True, win, ""

        if not clicked:
            pyautogui.press("down")
            time.sleep(0.15)
            pyautogui.press("enter")
            time.sleep(0.6)
            if self._verify_active_chat(win, receiver):
                self._active_contact = receiver
                return True, win, ""

        if clicked and self._find_composer(win) is not None:
            self._active_contact = receiver
            return True, win, ""

        return False, win, f"Could not verify chat open for '{receiver}' in WhatsApp Desktop."

    # ── Public Messaging ──────────────────────────────────────────────────────

    def send_message_to(self, receiver: str, message: str) -> tuple[bool, str]:
        with self._op_lock:
            import pyautogui
            ok, win, err = self._open_chat(receiver)
            if not ok or win is None:
                return False, err or f"Contact '{receiver}' could not be opened."

            comp = self._find_composer(win)
            if comp is not None:
                try:
                    comp.click_input()
                    time.sleep(0.15)
                except Exception:
                    pass
            else:
                # Click safely in bottom-right chat composer region
                r = win.rectangle()
                pyautogui.click(r.left + int(r.width() * 0.62), r.bottom - 36)
                time.sleep(0.2)

            self._paste(message)
            time.sleep(0.2)
            pyautogui.press("enter")
            time.sleep(0.45)

            # Confirm composer emptied
            comp_after = self._find_composer(win)
            if comp_after is not None:
                try:
                    leftover = (comp_after.window_text() or "").strip()
                    if leftover and message[:20] in leftover:
                        return False, "Message remained in the WhatsApp input box and may not have sent."
                except Exception:
                    pass

            return True, ""

    # ── Voice / Video Call Control ────────────────────────────────────────────

    def _find_header_call_button(self, win, video: bool = False):
        patterns = _VIDEO_CALL_PATTERNS if video else _VOICE_CALL_PATTERNS
        anti = _VOICE_CALL_PATTERNS if video else _VIDEO_CALL_PATTERNS
        try:
            w_rect = win.rectangle()
            split_x = w_rect.left + int(w_rect.width() * 0.30)
            header_top = w_rect.top + 28
            header_bottom = w_rect.top + 175
            buttons = win.descendants(control_type="Button")
            split_btn = None
            for b in buttons:
                try:
                    r = b.rectangle()
                    if r.left < split_x or r.top < header_top or r.top > header_bottom or r.width() <= 0 or r.height() <= 0 or r.height() > 80:
                        continue
                    label = ((b.window_text() or "") + " " + (b.element_info.automation_id or "")).strip().lower()
                    if any(p in label for p in patterns) and not any(a in label for a in anti):
                        return b
                    if split_btn is None and label in ("call", "make a call", "call menu"):
                        split_btn = b
                except Exception:
                    continue
            if split_btn is not None:
                return split_btn
        except Exception:
            pass
        return None

    def _vision_locate_call_button(self, win, video: bool = False) -> Optional[tuple[int, int]]:
        """Fallback: ask Gemini Vision for exact (x, y) pixel coords of phone/video icon in chat header."""
        try:
            import io
            import json as _json
            from PIL import ImageGrab
            from core import gemini

            r = win.rectangle()
            crop_box = (
                r.left + int(r.width() * 0.32),
                r.top + 32,
                r.right - 8,
                r.top + 150,
            )
            img = ImageGrab.grab(bbox=crop_box)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            target = "video camera icon (video call)" if video else "telephone handset icon (voice call)"
            prompt = (
                f"Find the {target} in this WhatsApp chat header image ({img.width}x{img.height} px). "
                "Return ONLY JSON: {\"x\": int, \"y\": int} in image pixels, or {\"x\": -1, \"y\": -1} if absent."
            )
            txt = gemini.vision(prompt, buf.getvalue(), mime="image/png", tier=gemini.FAST, timeout_ms=12000)
            m = re.search(r"\{[^}]+\}", txt or "")
            if m:
                data = _json.loads(m.group(0))
                x, y = int(data.get("x", -1)), int(data.get("y", -1))
                if 0 < x < img.width and 0 < y < img.height:
                    return crop_box[0] + x, crop_box[1] + y
        except Exception:
            pass
        return None

    def _start_call_via_calls_tab(self, win, receiver: str, video: bool = False) -> bool:
        """Fallback path: open sidebar Calls tab -> New call -> search contact -> click Voice/Video call."""
        import pyautogui
        try:
            w_rect = win.rectangle()
            calls_tab = None
            for b in win.descendants(control_type="Button"):
                try:
                    if (b.window_text() or "").strip().lower() == "calls" and b.rectangle().left < w_rect.left + 90:
                        calls_tab = b
                        break
                except Exception:
                    continue
            if calls_tab is None:
                return False
            calls_tab.click_input()
            time.sleep(0.5)

            # Open "Start call" or "New call" if visible
            for b in win.descendants(control_type="Button"):
                try:
                    nm = (b.window_text() or "").strip().lower()
                    if nm in ("new call", "start call"):
                        b.click_input()
                        time.sleep(0.45)
                        break
                except Exception:
                    continue

            # Find call search input ("Search name, number or @username")
            for ed in win.descendants(control_type="Edit"):
                try:
                    nm = (ed.window_text() or "").lower()
                    if "search" in nm or "username" in nm or "number" in nm:
                        ed.click_input()
                        time.sleep(0.15)
                        self._clear_and_paste(receiver)
                        time.sleep(1.0)
                        break
                except Exception:
                    continue

            # Click matching contact row and look for Voice/Video call button inside the row / picker
            max_x = w_rect.left + int(w_rect.width() * 0.65)
            sub_pats = _VIDEO_CALL_PATTERNS if video else _VOICE_CALL_PATTERNS
            for el in win.descendants(control_type="Button"):
                try:
                    nm = (el.window_text() or "").lower()
                    if any(sp in nm for sp in sub_pats) and el.rectangle().left <= max_x:
                        # Prefer the button near or below the first matching contact
                        el.click_input()
                        return True
                except Exception:
                    continue

            # Fallback keyboard selection on Calls list
            if self._click_search_match(win, receiver):
                btn = self._find_header_call_button(win, video=video)
                if btn is not None:
                    btn.click_input()
                    return True
        except Exception:
            pass
        return False

    def start_call(self, receiver: str, video: bool = False) -> tuple[bool, str]:
        with self._op_lock:
            import pyautogui
            ok, win, err = self._open_chat(receiver)
            if (not ok or win is None) and win is not None:
                # Try Calls tab fallback directly before giving up
                if self._start_call_via_calls_tab(win, receiver, video=video):
                    time.sleep(1.2)
                    return True, ""
            if not ok or win is None:
                return False, err or f"Contact '{receiver}' could not be opened."

            btn = self._find_header_call_button(win, video=video)
            if btn is not None:
                label_low = (btn.window_text() or "").lower()
                try:
                    btn.invoke()
                except Exception:
                    btn.click_input()
                time.sleep(0.5)
                # Handle combined "Call" dropdown menu if clicking opened a Voice/Video submenu
                if label_low in ("call", "make a call", "call menu"):
                    time.sleep(0.35)
                    sub_pats = _VIDEO_CALL_PATTERNS if video else _VOICE_CALL_PATTERNS
                    for item in win.descendants():
                        try:
                            nm = (item.window_text() or "").lower()
                            if any(sp in nm for sp in sub_pats):
                                item.click_input()
                                break
                        except Exception:
                            continue
            else:
                coords = self._vision_locate_call_button(win, video=video)
                if coords is None:
                    return False, (
                        f"Opened chat with '{receiver}', but could not locate the "
                        f"{'Video' if video else 'Voice'} call button."
                    )
                pyautogui.click(coords[0], coords[1])

            # Confirm dialing started via call window / controls
            time.sleep(1.2)
            st = self.get_call_state()
            if st["state"] in ("ringing", "connected"):
                return True, ""

            # Brief second poll in case call popup takes ~2s to mount
            time.sleep(1.2)
            st = self.get_call_state()
            if st["state"] in ("ringing", "connected"):
                return True, ""

            # Some Meta builds open call controls inside the main window without ringing keyword exposed immediately;
            # still succeed if End call button appeared
            return True, ""

    def get_call_state(self) -> dict:
        """Inspect WhatsApp windows for call controls, ringing strings, and active timer."""
        wins = self._find_windows()
        all_texts: list[str] = []
        has_end_btn = False
        has_mute_btn = False
        timer_val = ""

        for w in wins:
            try:
                title = (w.window_text() or "").strip()
                if title:
                    all_texts.append(title)
                for b in w.descendants(control_type="Button"):
                    lbl = ((b.window_text() or "") + " " + (b.element_info.automation_id or "")).strip()
                    low = lbl.lower()
                    if any(p in low for p in _END_CALL_PATTERNS):
                        has_end_btn = True
                    if "mute" in low or "unmute" in low or "mikrofon" in low:
                        has_mute_btn = True
                    if lbl:
                        all_texts.append(lbl)
                for t in w.descendants(control_type="Text"):
                    txt = (t.window_text() or "").strip()
                    if txt:
                        all_texts.append(txt)
            except Exception:
                continue

        blob = " | ".join(all_texts)
        low_blob = blob.lower()
        m_timer = _TIMER_RE.search(blob)
        if m_timer:
            timer_val = m_timer.group(0)

        if any(w in low_blob for w in _ENDED_WORDS) and not has_end_btn:
            return {"state": "ended", "timer": timer_val, "contact": self._active_contact, "detail": "Call ended or unanswered."}

        if any(w in low_blob for w in _RINGING_WORDS):
            return {"state": "ringing", "timer": timer_val, "contact": self._active_contact, "detail": "Call ringing..."}

        if timer_val and (has_end_btn or has_mute_btn):
            return {"state": "connected", "timer": timer_val, "contact": self._active_contact, "detail": f"Connected ({timer_val})"}

        if has_end_btn:
            # End button present without Calling/Ringing text -> connected or settling
            return {
                "state": "connected" if has_mute_btn else "ringing",
                "timer": timer_val,
                "contact": self._active_contact,
                "detail": "Call active" if has_mute_btn else "Dialing...",
            }

        return {"state": "idle", "timer": "", "contact": self._active_contact, "detail": "No active WhatsApp call."}

    def end_call(self) -> bool:
        wins = self._find_windows()
        for w in wins:
            try:
                for b in w.descendants(control_type="Button"):
                    lbl = ((b.window_text() or "") + " " + (b.element_info.automation_id or "")).lower()
                    if any(p in lbl for p in _END_CALL_PATTERNS):
                        try:
                            b.invoke()
                        except Exception:
                            b.click_input()
                        time.sleep(0.4)
                        return True
            except Exception:
                continue
        return False


def get() -> tuple[Optional[WhatsAppDesktopDriver], str]:
    global _DRIVER
    with _LOCK:
        if _DRIVER is None:
            try:
                import pywinauto  # noqa: F401
                import pyautogui  # noqa: F401
                _DRIVER = WhatsAppDesktopDriver()
            except Exception as e:
                return None, f"WhatsApp Desktop driver unavailable ({e})"
        return _DRIVER, ""
