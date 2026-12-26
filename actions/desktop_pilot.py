"""
actions/desktop_pilot.py — SHAVIS SI Desktop Pilot, Visual Guide & Background Control.

Capabilities:
  - UI Automation element inspection & Set-of-Mark tagging (`inspect_screen`)
  - Click-through visual guidance on the real desktop (`guide`, `clear_guide`)
  - Grounded element control (`act_element`) with mouse speed control & safety gate
  - Cursor-free background window automation (`background_act`) via Windows UIA
  - Multi-step closed-loop desktop workflows (`run_task`) with Esc x2 kill-switch & user yield
  - Zero-latency local grammar command execution (`instant`)
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any

from core import hud_overlay, pilot_safety
from memory.config_manager import get_pilot_config, is_app_shielded

_CACHE_LOCK = threading.RLock()
_LAST_VIEW = None
_ACTIVE_GUARD: pilot_safety.PilotGuard | None = None
_PILOT_LOCK = threading.Lock()


def _set_last_view(view) -> None:
    global _LAST_VIEW
    with _CACHE_LOCK:
        _LAST_VIEW = view


def _get_last_view():
    with _CACHE_LOCK:
        return _LAST_VIEW


def _find_element_in_view(view, element_id: int | None = None, description: str = ""):
    if view is None:
        return None
    if element_id is not None:
        try:
            el = view.by_id(int(element_id))
            if el is not None:
                return el
        except Exception:
            pass
    q = (description or "").strip().lower()
    if not q:
        return None
    words = [w for w in re.split(r"[^a-z0-9]+", q) if len(w) >= 2]
    best = None
    best_score = 0.0
    for el in getattr(view, "elements", []) or []:
        hay = f"{getattr(el, 'name', '')} {getattr(el, 'value', '')} {getattr(el, 'role', '')}".lower().strip()
        if not hay:
            continue
        if q == hay:
            return el
        score = 0.0
        if q in hay:
            score += 5.0
        if words:
            hits = sum(1 for w in words if w in hay)
            score += hits * 2.0
            if hits == len(words):
                score += 2.0
        if getattr(el, "interactable", False):
            score += 0.5
        if score > best_score:
            best_score = score
            best = el
    return best if best_score >= 2.0 else None


def _visual_find_coords(description: str) -> tuple[int, int] | None:
    try:
        from actions.computer_control import _screen_find
        return _screen_find(description)
    except Exception:
        return None


def _capture_view_and_check_privacy(target_app: str = ""):
    from core import screenact, screenview

    if target_app:
        screenact.focus_app(target_app)
        time.sleep(0.25)

    view = screenview.look()
    if view.source == "self" and not target_app:
        screenact.step_aside()
        time.sleep(0.20)
        view = screenview.look()

    if is_app_shielded(getattr(view, "app", ""), getattr(view, "title", "")):
        return None, f"Privacy Shield blocked inspection of protected app '{view.app or view.title}'."

    _set_last_view(view)
    return view, ""


def _format_element_lines(view, limit: int = 50) -> str:
    els = list(getattr(view, "elements", []) or [])
    if not els:
        return "(No interactive UI elements detected on front window.)"
    lines = []
    count = 0
    for el in els:
        if not (el.name or el.value):
            continue
        if getattr(el, "secret", False):
            label = "[PASSWORD_FIELD]"
        else:
            label = f'"{el.name[:55]}"' if el.name else f'"{el.value[:55]}"'
        cx, cy = el.center()
        state = " (disabled)" if not el.enabled else ""
        lines.append(f"#{el.id} {el.role} {label}{state} @{cx},{cy}")
        count += 1
        if count >= limit:
            break
    return "\n".join(lines) if lines else "(Only unlabeled containers found.)"


def _run_instant_command(text: str, cfg: dict, player=None) -> str | None:
    """Zero-latency desktop command grammar (open, scroll, tab, zoom, click, press, type)."""
    from core import screenact

    raw = (text or "").strip()
    if not raw:
        return None
    cleaned = re.sub(r"^(?:please\s+|hey\s+shavis[,\s]+|shavis[,\s]+|can you\s+)+", "", raw, flags=re.I).strip()
    cleaned = cleaned.rstrip(".!").strip()
    low = cleaned.lower()

    verdict, reason = pilot_safety.evaluate_action_safety(
        "type" if low.startswith("type ") else "press",
        text=cleaned,
        confirmations=cfg.get("safety_confirmations", True),
        password_shield=cfg.get("password_shield", True),
    )
    if verdict == "deny":
        return reason

    if low in ("next tab", "switch tab"):
        screenact.press(["ctrl", "tab"])
        return "Switched to next tab."
    if low in ("previous tab", "prev tab", "last tab"):
        screenact.press(["ctrl", "shift", "tab"])
        return "Switched to previous tab."
    if low == "zoom in":
        screenact.press(["ctrl", "="])
        return "Zoomed in."
    if low == "zoom out":
        screenact.press(["ctrl", "-"])
        return "Zoomed out."
    if low == "zoom reset":
        screenact.press(["ctrl", "0"])
        return "Reset zoom."

    m_scroll = re.match(r"^(?:scroll|page)\s+(up|down)(?:\s+(?:by\s+)?(\d+|a|one|two|three|half))?(?:\s+(pages?|screens?|notches?|times?))?$", low)
    if m_scroll:
        dir_w = m_scroll.group(1)
        qty_w = (m_scroll.group(2) or "").lower()
        unit_w = (m_scroll.group(3) or "").lower()
        num_map = {"a": 1, "one": 1, "two": 2, "three": 3, "half": 0.5}
        qty = num_map.get(qty_w, float(qty_w) if qty_w.isdigit() else 3.0)
        notches = max(1, int(round(qty * 8))) if ("page" in unit_w or "screen" in unit_w or low.startswith("page ")) else int(max(1, min(30, qty)))
        clicks = notches if dir_w == "up" else -notches
        screenact.scroll(clicks)
        return f"Scrolled {dir_w} ({notches} notches)."

    if low in ("click", "click here", "click it"):
        import pyautogui
        x, y = pyautogui.position()
        screenact.click((int(x), int(y)))
        return f"Clicked at ({x}, {y})."
    if low in ("double click", "double-click"):
        import pyautogui
        x, y = pyautogui.position()
        screenact.double_click((int(x), int(y)))
        return f"Double-clicked at ({x}, {y})."
    if low in ("right click", "right-click"):
        import pyautogui
        x, y = pyautogui.position()
        screenact.right_click((int(x), int(y)))
        return f"Right-clicked at ({x}, {y})."

    if low.startswith("open "):
        app_target = cleaned[5:].strip().strip('"\'')
        if app_target and len(app_target) <= 60 and " and " not in low:
            from actions.open_app import open_app
            return open_app({"app_name": app_target}, player=player)

    if low.startswith("press "):
        chord_raw = cleaned[6:].strip()
        keys = [k.strip().lower() for k in re.split(r"[+\s]+", chord_raw) if k.strip()]
        if keys:
            v2, r2 = pilot_safety.evaluate_action_safety("press", keys="+".join(keys), confirmations=cfg.get("safety_confirmations", True))
            if v2 == "deny":
                return r2
            if v2 == "confirm":
                return pilot_safety.defer_action_for_confirmation(
                    f"pilot_press_{'+'.join(keys)}",
                    f"Press {'+'.join(keys)}",
                    r2,
                    lambda: (screenact.press(keys), f"Pressed {'+'.join(keys)}")[1],
                    player=player,
                )
            screenact.press(keys)
            return f"Pressed {'+'.join(keys)}."

    if low.startswith("type "):
        txt = cleaned[5:].strip()
        if len(txt) >= 2 and txt[0] == txt[-1] and txt[0] in ("'", '"'):
            txt = txt[1:-1]
        v2, r2 = pilot_safety.evaluate_action_safety(
            "type",
            text=txt,
            confirmations=cfg.get("safety_confirmations", True),
            password_shield=cfg.get("password_shield", True),
        )
        if v2 == "deny":
            return r2
        if v2 == "confirm":
            return pilot_safety.defer_action_for_confirmation(
                "pilot_type",
                "Type text with Enter",
                r2,
                lambda: (screenact.type_text(txt), f"Typed {len(txt)} chars.")[1],
                player=player,
            )
        screenact.type_text(txt)
        return f"Typed: {txt[:60]}"

    return None


def _background_uia_act(
    target_app: str,
    element_name: str = "",
    op: str = "click",
    text: str = "",
    direction: str = "down",
    cfg: dict | None = None,
    player=None,
) -> str:
    """
    Execute a UI action inside a background Windows app via UIA patterns
    WITHOUT moving the physical cursor or stealing focus when possible.
    """
    if os.name != "nt":
        return "Background UIA mode is currently supported on Windows only."
    if not target_app:
        return "Please specify 'target_app' for background_act."
    if is_app_shielded(target_app, element_name):
        return f"Privacy Shield blocked background access to protected app '{target_app}'."

    cfg = cfg or get_pilot_config()
    op_l = (op or "click").lower().strip()
    verdict, reason = pilot_safety.evaluate_action_safety(
        op_l,
        text=text,
        target_label=element_name,
        confirmations=cfg.get("safety_confirmations", True),
        password_shield=cfg.get("password_shield", True),
    )
    if verdict == "deny":
        return reason

    try:
        from pywinauto import Desktop
    except ImportError:
        return "pywinauto is not installed in this environment for background UIA control."

    q_app = target_app.strip().lower()
    win = None
    for w in Desktop(backend="uia").windows():
        try:
            title = (w.window_text() or "").lower()
            if q_app in title:
                win = w
                break
        except Exception:
            continue

    if win is None:
        return f"No open window matching '{target_app}' found."

    title = win.window_text() or target_app
    if is_app_shielded(target_app, title):
        return f"Privacy Shield blocked background access to '{title}'."

    q_el = (element_name or "").strip().lower()
    matches = []
    try:
        descendants = win.descendants()
    except Exception as e:
        return f"Could not inspect background controls of '{title}': {e}"

    for ctrl in descendants[:350]:
        try:
            cname = (ctrl.window_text() or getattr(ctrl.element_info, "name", "") or "").strip()
            ctype = (getattr(ctrl.element_info, "control_type", "") or "").lower()
            if not q_el:
                if op_l in ("set_value", "type") and ctype in ("edit", "document"):
                    matches.append((3, ctrl, cname or ctype))
            else:
                low_c = cname.lower()
                if q_el == low_c:
                    matches.append((10, ctrl, cname))
                elif q_el in low_c:
                    matches.append((5, ctrl, cname))
        except Exception:
            continue

    if not matches:
        return f"Could not find UI element '{element_name}' in background window '{title}'."

    matches.sort(key=lambda item: item[0], reverse=True)
    _, target_ctrl, resolved_name = matches[0]

    # Password shield check via UIA
    try:
        raw_el = getattr(target_ctrl.element_info, "element", None)
        if cfg.get("password_shield", True) and raw_el is not None and bool(getattr(raw_el, "CurrentIsPassword", 0)):
            return "Password Shield: refused automated background access to a password control."
    except Exception:
        pass

    def _perform() -> str:
        if op_l in ("set_value", "type"):
            try:
                target_ctrl.set_edit_text(text)
                return f"Set text in '{resolved_name}' inside '{title}' (background, cursor untouched)."
            except Exception:
                try:
                    vp = target_ctrl.iface_value
                    vp.SetValue(str(text))
                    return f"Updated ValuePattern on '{resolved_name}' inside '{title}'."
                except Exception as e:
                    return f"Background text entry failed on '{resolved_name}': {e}"

        if op_l == "scroll":
            try:
                sp = target_ctrl.iface_scroll
                amt = 2 if direction in ("down", "right") else 0
                sp.Scroll(0, amt)
                return f"Scrolled '{resolved_name}' inside '{title}'."
            except Exception as e:
                return f"Background scroll unsupported on '{resolved_name}': {e}"

        for method_name in ("invoke", "toggle", "select", "expand"):
            fn = getattr(target_ctrl, method_name, None)
            if callable(fn):
                try:
                    fn()
                    return f"Triggered {method_name}() on '{resolved_name}' inside '{title}' (background, cursor untouched)."
                except Exception:
                    continue
        return f"Control '{resolved_name}' in '{title}' does not expose background Invoke/Toggle patterns."

    if verdict == "confirm":
        return pilot_safety.defer_action_for_confirmation(
            f"pilot_bg_{resolved_name[:20]}",
            f"Background action on '{resolved_name}'",
            reason,
            _perform,
            player=player,
        )
    return _perform()


def _guide_visual(params: dict) -> str:
    """Draw non-clicking SI HUD visual guidance (circle/box/arrow/step/card)."""
    cfg = get_pilot_config()
    if not cfg.get("overlay_enabled", True):
        return "On-screen visual guide overlays are turned off in Desktop Pilot settings."

    ttl = max(2.0, min(30.0, float(params.get("seconds", 8.0) or 8.0)))
    color = str(params.get("color") or "cyan")
    label = str(params.get("label") or params.get("text") or "").strip()
    clear_first = params.get("clear_first", True)
    if clear_first:
        hud_overlay.clear()

    annotations = params.get("annotations")
    if isinstance(annotations, list) and annotations:
        drawn = 0
        view = _get_last_view()
        for item in annotations[:12]:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "circle").lower().strip()
            el_id = item.get("element_id")
            x, y, w, h = item.get("x"), item.get("y"), item.get("w"), item.get("h")
            if el_id is not None and view is not None:
                el = view.by_id(int(el_id))
                if el is not None:
                    x, y = el.center()
                    w, h = el.w, el.h
            it_lbl = str(item.get("label") or item.get("text") or "")
            it_col = str(item.get("color") or color)
            if kind == "box" and None not in (x, y):
                bw = int(w or 120)
                bh = int(h or 44)
                hud_overlay.box(int(x), int(y), bw, bh, label=it_lbl, color=it_col, ttl_s=ttl)
                drawn += 1
            elif kind == "step" and None not in (x, y):
                hud_overlay.step(int(item.get("num", drawn + 1)), int(x), int(y), label=it_lbl, color=it_col, ttl_s=ttl)
                drawn += 1
            elif kind == "arrow" and None not in (item.get("x1"), item.get("y1"), item.get("x2"), item.get("y2")):
                hud_overlay.arrow(int(item["x1"]), int(item["y1"]), int(item["x2"]), int(item["y2"]), label=it_lbl, color=it_col, ttl_s=ttl)
                drawn += 1
            elif kind == "card" and None not in (x, y):
                hud_overlay.card(int(x), int(y), it_lbl, color=it_col, ttl_s=ttl)
                drawn += 1
            elif None not in (x, y):
                hud_overlay.circle(int(x), int(y), r=int(item.get("r", 28)), label=it_lbl, color=it_col, ttl_s=ttl)
                drawn += 1
        return f"Displayed {drawn} SI HUD guide annotations on screen for {ttl:.0f}s."

    el_id = params.get("element_id")
    desc = str(params.get("description") or "").strip()
    view, err = _capture_view_and_check_privacy(str(params.get("target_app") or ""))
    if err and (el_id is not None or desc):
        return err

    target_el = _find_element_in_view(view, el_id, desc) if view is not None else None
    tx = params.get("x")
    ty = params.get("y")
    tw = params.get("w")
    th = params.get("h")

    if target_el is not None:
        tx, ty = target_el.center()
        tw, th = target_el.w, target_el.h
        if not label:
            label = target_el.name or desc or f"Element #{target_el.id}"
        hud_overlay.box(int(target_el.x), int(target_el.y), int(target_el.w), int(target_el.h), label=label, color="emerald", ttl_s=ttl)
        hud_overlay.arrow(max(20, int(tx) - 85), max(20, int(ty) - 65), int(tx), int(ty), color="cyan", ttl_s=ttl)
        return f"Pointed to '{label}' at ({tx}, {ty}) on screen for {ttl:.0f}s (Guide mode — did not click)."

    if (tx is None or ty is None) and desc:
        found = _visual_find_coords(desc)
        if found:
            tx, ty = found
            if not label:
                label = desc

    if tx is None or ty is None:
        return f"Could not locate '{desc or el_id}' visually on screen to point at."

    rad = max(20, int(max(tw or 56, th or 56) // 2))
    hud_overlay.circle(int(tx), int(ty), r=rad, label=label, color=color, ttl_s=ttl)
    hud_overlay.arrow(max(20, int(tx) - 85), max(20, int(ty) - 65), int(tx), int(ty), color="amber", ttl_s=ttl)
    return f"Highlighted '{label or 'target'}' at ({tx}, {ty}) on screen for {ttl:.0f}s."


def _act_grounded_element(params: dict, player=None) -> str:
    """Click/type/hover/scroll a UI element grounded by #ID or description."""
    from core import screenact

    cfg = get_pilot_config()
    op = str(params.get("op") or params.get("mode") or "click").lower().strip()
    text = str(params.get("text") or "")
    el_id = params.get("element_id")
    desc = str(params.get("description") or "").strip()
    target_app = str(params.get("target_app") or "").strip()

    view, err = _capture_view_and_check_privacy(target_app)
    if err:
        return err

    target_el = _find_element_in_view(view, el_id, desc)
    tx, ty = params.get("x"), params.get("y")

    if target_el is not None:
        tx, ty = target_el.center()
        el_label = target_el.name or desc or f"#{target_el.id}"
    elif (tx is None or ty is None) and desc:
        found = _visual_find_coords(desc)
        if found:
            tx, ty = found
        el_label = desc
    else:
        el_label = desc or f"({tx},{ty})"

    if tx is None or ty is None:
        return f"Could not find target UI element '{desc or el_id}'."

    verdict, reason = pilot_safety.evaluate_action_safety(
        op,
        text=text,
        target_label=el_label,
        element=target_el,
        confirmations=cfg.get("safety_confirmations", True),
        password_shield=cfg.get("password_shield", True),
    )
    if verdict == "deny":
        return reason

    dur = pilot_safety.mouse_duration_for_speed(cfg.get("mouse_speed", "normal"))

    def _exec() -> str:
        if cfg.get("overlay_enabled", True):
            hud_overlay.circle(int(tx), int(ty), r=22, label=el_label[:40], color="cyan", ttl_s=1.8)
        pt = (int(tx), int(ty))
        if op in ("click", "left_click"):
            res = screenact.click(pt, target_el) if target_el is not None else screenact.click(pt)
            return f"Clicked '{el_label}' at {pt}: {res}"
        if op == "double_click":
            res = screenact.double_click(pt, target_el) if target_el is not None else screenact.double_click(pt)
            return f"Double-clicked '{el_label}' at {pt}: {res}"
        if op == "right_click":
            res = screenact.right_click(pt, target_el) if target_el is not None else screenact.right_click(pt)
            return f"Right-clicked '{el_label}' at {pt}: {res}"
        if op == "hover":
            import pyautogui
            pyautogui.moveTo(int(tx), int(ty), duration=dur)
            return f"Hovered over '{el_label}' at {pt}."
        if op in ("set_value", "type", "smart_type"):
            if target_el is not None:
                res = screenact.set_value(target_el, text)
                return f"Entered text into '{el_label}': {res}"
            screenact.click(pt)
            time.sleep(0.1)
            screenact.type_text(text)
            return f"Clicked {pt} and typed {len(text)} chars."
        if op == "focus" and target_el is not None:
            screenact.hover(pt)
            return f"Focused '{el_label}'."
        return f"Unsupported act_element op: {op}"

    if verdict == "confirm":
        return pilot_safety.defer_action_for_confirmation(
            f"pilot_act_{el_label[:24]}",
            f"Confirm desktop action: {op}",
            reason,
            _exec,
            player=player,
        )
    return _exec()


def _run_pilot_task(params: dict, player=None) -> str:
    """Closed-loop multi-step desktop automation with Esc x2 stop, mouse yield, and step verification."""
    global _ACTIVE_GUARD

    goal = str(params.get("goal") or params.get("text") or "").strip()
    if not goal:
        return "Please provide a clear 'goal' for desktop_pilot run_task."

    cfg = get_pilot_config()
    mode = str(params.get("mode") or cfg.get("mode") or "drive").lower().strip()
    if mode not in ("drive", "guide", "background"):
        mode = "drive"
    target_app = str(params.get("target_app") or "").strip()
    max_steps = max(1, min(15, int(params.get("max_steps") or 8)))
    verify_steps = bool(params.get("verify_steps", cfg.get("verify_steps", True)))

    if not _PILOT_LOCK.acquire(blocking=False):
        return "Another Desktop Pilot task is already running. Call action='stop' or press Esc twice to stop it first."

    guard = pilot_safety.PilotGuard(
        double_esc_stop=cfg.get("double_esc_stop", True),
        pause_on_user_input=cfg.get("pause_on_user_input", True) and (mode == "drive"),
    )
    _ACTIVE_GUARD = guard
    guard.start()

    history: list[str] = []
    status_note = "max_steps"

    try:
        from actions.screen_processor import _capture_screen
        from core import gemini, screenact
        from google.genai import types as gtypes

        banner_hint = (
            f"SI PILOT {mode.upper()} · {goal[:44]}"
            + (" · ESC x2 STOP · MOVE MOUSE TO PAUSE" if mode == "drive" else " · GUIDE ONLY (NO CLICKS)")
        )
        if cfg.get("overlay_enabled", True):
            hud_overlay.pilot_banner(banner_hint, mode=mode)

        if target_app and mode in ("drive", "guide"):
            screenact.focus_app(target_app)
            time.sleep(0.3)

        dur = pilot_safety.mouse_duration_for_speed(cfg.get("mouse_speed", "normal"))
        custom_instr = cfg.get("custom_instructions") or ""

        for step_idx in range(1, max_steps + 1):
            if guard.stopped:
                status_note = guard.stop_reason or "Stopped by user (Esc x2)"
                break
            if guard.paused:
                status_note = guard.pause_reason or "Paused because user took control of mouse/keyboard"
                break

            view, priv_err = _capture_view_and_check_privacy(target_app if step_idx == 1 else "")
            if priv_err:
                status_note = priv_err
                break

            img_bytes, mime_t = _capture_screen()
            el_table = _format_element_lines(view, limit=55)

            prompt = (
                f"You are SHAVIS SI Desktop Pilot operating in '{mode}' mode on {view.os_name}.\n"
                f"GOAL: {goal}\n"
                f"ACTIVE WINDOW: app='{view.app}' title='{view.title}'\n"
                f"STEP: {step_idx}/{max_steps}\n"
                f"{('USER INSTRUCTIONS: ' + custom_instr + chr(10)) if custom_instr else ''}"
                f"PREVIOUS STEPS:\n{chr(10).join(history[-5:]) if history else '(none yet)'}\n\n"
                f"VISIBLE UI ELEMENTS (#id role \"label\" @x,y):\n{el_table}\n\n"
                "Respond with STRICT JSON ONLY (no markdown fences) picking ONE next step:\n"
                '{"action": "click|double_click|right_click|type|press|scroll|guide|background_act|done|fail", '
                '"element_id": int_or_null, "x": int_or_null, "y": int_or_null, '
                '"text": "", "keys": "", "direction": "down", "amount": 3, "label": "short reason"}\n'
                "Rules:\n"
                "- In 'guide' mode, use ONLY action='guide' (draws visual highlights) or 'done'/'fail'; NEVER click or type.\n"
                "- In 'background' mode, prefer action='background_act' targeting the element label without moving mouse.\n"
                "- Never guess coordinates when an #element_id matches the target.\n"
                "- Never interact with password fields.\n"
                "- Return action='done' as soon as the screenshot confirms the GOAL is achieved."
            )

            resp = gemini.call(
                [gtypes.Part.from_bytes(data=img_bytes, mime_type=mime_t), prompt],
                tier=gemini.FAST,
                timeout_ms=25_000,
            )
            if resp is None or not (resp.text or "").strip():
                history.append(f"Step {step_idx}: planner returned empty response")
                continue

            raw_txt = resp.text.strip()
            m_json = re.search(r"\{.*\}", raw_txt, re.S)
            if not m_json:
                history.append(f"Step {step_idx}: unparseable plan '{raw_txt[:60]}'")
                continue
            try:
                step = json.loads(m_json.group(0))
            except Exception:
                history.append(f"Step {step_idx}: invalid JSON plan")
                continue

            act = str(step.get("action") or "").lower().strip()
            lbl = str(step.get("label") or act)
            if act == "done":
                status_note = f"Completed: {lbl}"
                break
            if act == "fail":
                status_note = f"Stopped: {lbl}"
                break

            el_id = step.get("element_id")
            el_obj = view.by_id(int(el_id)) if el_id is not None else None
            verdict, reason = pilot_safety.evaluate_action_safety(
                act,
                text=str(step.get("text") or ""),
                keys=str(step.get("keys") or ""),
                target_label=lbl,
                element=el_obj,
                confirmations=cfg.get("safety_confirmations", True),
                password_shield=cfg.get("password_shield", True),
            )
            if verdict == "deny":
                history.append(f"Step {step_idx}: DENIED ({reason})")
                status_note = reason
                break
            if verdict == "confirm":
                ok = pilot_safety.request_user_confirmation(
                    f"SI Pilot Step {step_idx}: {lbl[:50]}",
                    reason,
                    timeout_s=25.0,
                    guard=guard,
                )
                if not ok:
                    history.append(f"Step {step_idx}: cancelled by user/timeout")
                    status_note = f"Paused — confirmation declined for '{lbl}'"
                    break

            guard.mark_agent_action(True)
            try:
                if mode == "guide" or act == "guide":
                    gx = step.get("x")
                    gy = step.get("y")
                    if el_obj is not None:
                        gx, gy = el_obj.center()
                    if gx is not None and gy is not None and cfg.get("overlay_enabled", True):
                        hud_overlay.step(step_idx, int(gx), int(gy), label=lbl, color="emerald", ttl_s=10.0)
                    history.append(f"Step {step_idx}: guided step at ({gx},{gy}) - {lbl}")
                    if mode == "guide":
                        status_note = f"Guided on screen: {lbl}"
                        break
                elif act == "background_act":
                    res = _background_uia_act(
                        target_app or view.app,
                        element_name=lbl if el_obj is None else el_obj.name,
                        op="set_value" if step.get("text") else "click",
                        text=str(step.get("text") or ""),
                        cfg=cfg,
                        player=player,
                    )
                    history.append(f"Step {step_idx}: bg -> {res[:80]}")
                elif act in ("click", "double_click", "right_click"):
                    tx = el_obj.center()[0] if el_obj else step.get("x")
                    ty = el_obj.center()[1] if el_obj else step.get("y")
                    if tx is None or ty is None:
                        history.append(f"Step {step_idx}: missing target coordinates")
                        continue
                    if cfg.get("overlay_enabled", True):
                        hud_overlay.circle(int(tx), int(ty), r=20, label=lbl[:30], color="cyan", ttl_s=1.5)
                    import pyautogui
                    pyautogui.moveTo(int(tx), int(ty), duration=dur)
                    if act == "double_click":
                        screenact.double_click((int(tx), int(ty)), el_obj)
                    elif act == "right_click":
                        screenact.right_click((int(tx), int(ty)), el_obj)
                    else:
                        screenact.click((int(tx), int(ty)), el_obj)
                    history.append(f"Step {step_idx}: {act} '{lbl}' at ({tx},{ty})")
                elif act == "type":
                    txt = str(step.get("text") or "")
                    if el_obj is not None:
                        screenact.set_value(el_obj, txt)
                    else:
                        screenact.type_text(txt)
                    history.append(f"Step {step_idx}: typed {len(txt)} chars")
                elif act == "press":
                    k_list = [k.strip() for k in re.split(r"[+\s]+", str(step.get("keys") or "")) if k.strip()]
                    if k_list:
                        screenact.press(k_list)
                        history.append(f"Step {step_idx}: pressed {'+'.join(k_list)}")
                elif act == "scroll":
                    amt = max(1, min(20, int(step.get("amount") or 3)))
                    d = str(step.get("direction") or "down").lower()
                    screenact.scroll(amt if d == "up" else -amt)
                    history.append(f"Step {step_idx}: scrolled {d} {amt}")
            finally:
                guard.mark_agent_action(False)

            if verify_steps:
                time.sleep(0.45)

        return (
            f"SI Desktop Pilot ({mode}) finished — {status_note}.\n"
            + ("Steps taken:\n  " + "\n  ".join(history) if history else "")
        ).strip()

    except Exception as e:
        return f"SI Desktop Pilot failed: {e}"
    finally:
        guard.stop()
        _ACTIVE_GUARD = None
        if mode != "guide":
            hud_overlay.clear()
        else:
            hud_overlay.pilot_banner(None)
        _PILOT_LOCK.release()


def desktop_pilot(parameters: dict, player=None, response=None, session_memory=None) -> str:
    """
    Unified SHAVIS SI Desktop Pilot dispatcher.
    Actions:
      inspect_screen | guide | clear_guide | act_element | background_act | instant | run_task | status | stop
    """
    params = parameters or {}
    action = str(params.get("action") or "status").lower().strip()
    cfg = get_pilot_config()

    if action == "status":
        running = _ACTIVE_GUARD is not None and not _ACTIVE_GUARD.stopped
        return (
            f"Desktop Pilot Status — mode={cfg['mode']}, mouse_speed={cfg['mouse_speed']}, "
            f"overlay={cfg['overlay_enabled']}, pause_on_mouse={cfg['pause_on_user_input']}, "
            f"esc_x2_stop={cfg['double_esc_stop']}, safety_confirm={cfg['safety_confirmations']}, "
            f"password_shield={cfg['password_shield']}, active_task={running}"
        )

    if action == "stop":
        g = _ACTIVE_GUARD
        if g is not None:
            g.trigger_stop("Stopped via desktop_pilot stop tool")
        hud_overlay.clear()
        return "Stopped active Desktop Pilot task and cleared screen overlays."

    if action == "clear_guide":
        hud_overlay.clear()
        return "Cleared all on-screen HUD guide annotations."

    if action in ("inspect_screen", "list_elements"):
        target_app = str(params.get("target_app") or "").strip()
        view, err = _capture_view_and_check_privacy(target_app)
        if err:
            return err
        show_marks = bool(params.get("show_marks", True))
        if show_marks and cfg.get("overlay_enabled", True) and getattr(view, "elements", None):
            hud_overlay.elements(view.elements, ttl_s=float(params.get("seconds", 8.0) or 8.0))
        limit = max(10, min(100, int(params.get("limit") or 50)))
        win_titles = []
        for w in (getattr(view, "windows", None) or [])[:8]:
            if isinstance(w, dict):
                win_titles.append(f"{w.get('app', '')}: {str(w.get('title', ''))[:45]}")
            elif isinstance(w, (tuple, list)):
                app_s = str(w[0] if len(w) > 0 else "")
                title_s = str(w[1] if len(w) > 1 else "")
                win_titles.append(f"{app_s}: {title_s[:45]}")
        return (
            f"Active Window: {view.app} — '{view.title}' ({view.source}, {view.scan_ms:.0f}ms)\n"
            f"Open Windows: {', '.join(win_titles) or '(none)'}\n"
            f"Elements:\n{_format_element_lines(view, limit=limit)}"
        )

    if action == "guide":
        return _guide_visual(params)

    if action == "act_element":
        return _act_grounded_element(params, player=player)

    if action == "background_act":
        return _background_uia_act(
            target_app=str(params.get("target_app") or ""),
            element_name=str(params.get("description") or params.get("label") or params.get("element_name") or ""),
            op=str(params.get("op") or "click"),
            text=str(params.get("text") or ""),
            direction=str(params.get("direction") or "down"),
            cfg=cfg,
            player=player,
        )

    if action == "instant":
        res = _run_instant_command(str(params.get("text") or ""), cfg, player=player)
        return res if res is not None else "No instant command matched; use computer_control or desktop_pilot run_task."

    if action == "run_task":
        return _run_pilot_task(params, player=player)

    return f"Unknown desktop_pilot action: '{action}'"


TOOL = {
    "name": "desktop_pilot",
    "description": (
        "SHAVIS SI Desktop Pilot for visual screen guidance, UI element control, and cursor-free background automation. "
        "Use action='guide' whenever the user asks 'where is X?', 'show me how to...', or 'point to ...' "
        "— it draws glowing highlights, arrows, and cards directly over the screen without clicking. "
        "Use action='inspect_screen' to read live clickable UI elements with exact #id tags (and Set-of-Mark badges). "
        "Use action='act_element' to click/type/hover accurately on a UI element by #element_id or description. "
        "Use action='background_act' to click buttons or type inside another window WITHOUT moving the user's cursor. "
        "Use action='run_task' with 'goal' for multi-step desktop workflows (auto-verified, Esc x2 emergency stop, "
        "yields when user moves mouse, password shield & safety confirmation gated). "
        "Use action='clear_guide' to remove overlay highlights, action='stop' to abort, action='status' for settings."
    ),
    "brief": "SI Desktop Pilot: visual Guide arrows/highlights, UI element inspection/clicking, cursor-free background_act, and multi-step run_task.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "inspect_screen | guide | clear_guide | act_element | background_act | instant | run_task | status | stop",
            },
            "goal": {"type": "STRING", "description": "For run_task: multi-step goal to perform on desktop"},
            "description": {"type": "STRING", "description": "Natural description or label of target button/field/element"},
            "element_id": {"type": "INTEGER", "description": "Element #id returned by inspect_screen"},
            "target_app": {"type": "STRING", "description": "App/window title substring to focus or control in background"},
            "op": {"type": "STRING", "description": "For act_element/background_act: click | double_click | right_click | hover | set_value | type | scroll | focus"},
            "mode": {"type": "STRING", "description": "For run_task: drive | guide | background"},
            "text": {"type": "STRING", "description": "Text to type/set, callout card message, or instant command"},
            "label": {"type": "STRING", "description": "Short label shown next to visual highlight/arrow"},
            "color": {"type": "STRING", "description": "Overlay color: cyan | emerald | amber | red | blue | purple"},
            "x": {"type": "INTEGER", "description": "Optional screen X coordinate"},
            "y": {"type": "INTEGER", "description": "Optional screen Y coordinate"},
            "seconds": {"type": "NUMBER", "description": "How long guide overlay stays on screen (default 8s)"},
            "max_steps": {"type": "INTEGER", "description": "Max steps for run_task (1-15, default 8)"},
            "show_marks": {"type": "BOOLEAN", "description": "For inspect_screen: show numbered #id badges on screen (default true)"},
        },
        "required": ["action"],
    },
    "handler": desktop_pilot,
}
