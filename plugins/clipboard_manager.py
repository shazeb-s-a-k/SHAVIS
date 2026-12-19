"""
Smart AI Clipboard & History Hub Plugin for SHAVIS.
Provides clipboard history management, smart formatting, text cleaning,
and an optional interactive futuristic HUD floating manager window.
"""

import os
import sys
import json
import time
import subprocess
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
DATA_FILE = plugin_data("clipboard_history.json")

PLUGIN = {
    "name": "clipboard_manager",
    "description": (
        "Manages clipboard history, formats clipboard content, converts case, "
        "prettifies JSON, cleans text, or opens the futuristic clipboard manager window. "
        "Trigger when user asks to 'show clipboard', 'clipboard history', 'copy from history', "
        "'format clipboard as json', or 'clean clipboard text'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'show_ui', 'read_last', 'clear_history', 'format_json', 'upper', 'lower', or 'count'",
            }
        },
        "required": [],
    },
}

def _load_history() -> list[dict]:
    if not DATA_FILE.exists():
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []

def _save_history(items: list[dict]):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(items[-50:], f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def add_to_history(text: str):
    if not text or not text.strip():
        return
    text = text.strip()
    history = _load_history()
    # avoid immediate duplicates
    if history and history[-1].get("text") == text:
        return
    history.append({
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "text": text,
        "preview": text[:80].replace("\n", " ") + ("..." if len(text) > 80 else "")
    })
    _save_history(history)

def get_current_clipboard() -> str:
    try:
        import pyperclip
        return pyperclip.paste()
    except Exception:
        pass
    if os.name == 'nt':
        try:
            res = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], capture_output=True, text=True, timeout=3)
            return res.stdout.strip()
        except Exception:
            pass
    return ""

def set_current_clipboard(text: str):
    try:
        import pyperclip
        pyperclip.copy(text)
        add_to_history(text)
        return
    except Exception:
        pass
    if os.name == 'nt':
        try:
            p = subprocess.Popen(["clip"], stdin=subprocess.PIPE, text=True)
            p.communicate(input=text)
            add_to_history(text)
        except Exception:
            pass

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "show_ui").lower().strip()
    
    current = get_current_clipboard()
    if current:
        add_to_history(current)
        
    history = _load_history()

    if action == "show_ui":
        ui_script = Path(__file__).resolve().parent / "_clipboard_ui.py"
        if ui_script.exists():
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            msg = "Opened the Smart Clipboard HUD overlay."
        else:
            msg = f"Clipboard currently has {len(current)} characters. History holds {len(history)} entries."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif action == "format_json":
        if not current:
            return "Sir, your clipboard is currently empty."
        try:
            parsed = json.loads(current)
            formatted = json.dumps(parsed, indent=2, ensure_ascii=False)
            set_current_clipboard(formatted)
            msg = "Prettified JSON content and saved back to your clipboard."
        except Exception as e:
            msg = f"Clipboard content is not valid JSON: {e}"
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif action == "upper":
        if not current:
            return "Sir, clipboard is empty."
        set_current_clipboard(current.upper())
        msg = "Converted clipboard text to UPPERCASE."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif action == "lower":
        if not current:
            return "Sir, clipboard is empty."
        set_current_clipboard(current.lower())
        msg = "Converted clipboard text to lowercase."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif action == "clear_history":
        _save_history([])
        msg = "Cleared all saved clipboard history."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    else:
        # Default: read last
        if not history:
            return "Sir, your clipboard history is currently empty."
        last_item = history[-1]
        msg = f"Last clipboard snippet ({last_item['timestamp']}): {last_item['preview']}"
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg
