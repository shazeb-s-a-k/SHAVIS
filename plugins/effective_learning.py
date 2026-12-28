"""
plugins/effective_learning.py — SHAVIS Effective Learning & Lab Mode (In-Process)
"""
from __future__ import annotations
import json
import subprocess
import os
import sys
from pathlib import Path

PLUGIN = {
    "name": "effective_learning",
    "description": (
        "Controls the Effective Learning and Lab Mode Dashboard. "
        "CRITICAL RULE: If the user says 'I sent you something', 'explain this', 'solve this', "
        "'what is on the screen', 'check the dashboard', or asks for a derivation/explanation "
        "without providing text, YOU MUST call this tool with action='read_selection' to retrieve "
        "the text they highlighted in the PDF dashboard!"
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["open", "read_selection", "status"],
                "description": "The operation to perform."
            }
        },
        "required": ["action"]
    }
}

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
STATE_FILE = plugin_data("learning_state.json")

def _ensure_state():
    if not STATE_FILE.exists():
        STATE_FILE.write_text(json.dumps({
            "active": False,
            "book_name": "",
            "selection": "",
            "pending": False
        }, indent=2), encoding="utf-8")

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = str(parameters.get("action") or "open").strip().lower()
    _ensure_state()

    if action == "open":
        try:
            ui_script = Path(__file__).resolve().parent / "_effective_learning_ui.py"
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            
            if player:
                try:
                    player.write_log("SYS: Effective Learning Dashboard launched (Out-of-process).")
                except Exception:
                    pass
                    
            return "Switching to Effective Learning mode, sir. The Lab Dashboard is opening on your screen."
        except Exception as e:
            return f"Failed to launch dashboard out-of-process: {e}"

    elif action == "read_selection":
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            text = (data.get("selection") or "").strip()
            snap_file = STATE_FILE.with_name("learning_snapshot.jpg")
            has_snap = snap_file.is_file() and snap_file.stat().st_size > 200

            if not text:
                if has_snap:
                    return (
                        "No text selection was copied in Smart Learning Studio, BUT a live Smart Learning "
                        "page/ink snapshot exists. Call screen_process(angle='learning') immediately to view "
                        "the current PDF page and handwritten Pen/Highlighter notes."
                    )
                return (
                    "Sir, there is no text highlighted in the dashboard. Check the SYSTEM CONTEXT in the "
                    "user's message for an attached image/file, or call screen_process(angle='whiteboard') "
                    "if they asked about the Whiteboard."
                )

            data["pending"] = False
            STATE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

            snap_hint = (
                "\nNote: If the user also drew annotations/diagrams on the Smart Learning page, call screen_process(angle='learning') to see them."
                if has_snap else ""
            )
            return f"""The user has highlighted the following text/equation from the PDF:

{text}

CRITICAL INSTRUCTION: Analyze, explain, or solve this step-by-step. If the user asked you to explain it on the whiteboard, YOU MUST immediately use the 'interactive_whiteboard' tool to draw/write the breakdown visually on their screen!{snap_hint}"""
        except Exception as e:
            return f"Sir, I encountered an error reading the dashboard state: {e}"

    elif action == "status":
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            book = data.get("book_name") or "None"
            return f"Lab Mode is online. Current material: {book}."
        except Exception:
            return "Lab Mode is currently offline."

    return f"Action '{action}' completed."
