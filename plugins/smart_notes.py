"""
Smart Notes & Cyber Knowledge Scratchpad Plugin for SHAVIS.
Provides voice/text note-taking with tagging, keyword search,
and an optional futuristic cyberpunk notes dashboard.
"""

import os
import sys
import json
import time
import subprocess
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
NOTES_FILE = plugin_data("notes_data.json")

PLUGIN = {
    "name": "smart_notes",
    "description": (
        "Takes, searches, and manages quick notes, ideas, and knowledge snippets. "
        "Trigger when user asks to 'take a note', 'save note', 'read my notes', "
        "'search notes', 'show my notes', or 'open notepad'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'add', 'list', 'search', 'show_ui', or 'clear'",
            },
            "content": {
                "type": "STRING",
                "description": "The note content or text to save",
            },
            "tag": {
                "type": "STRING",
                "description": "Optional category tag (e.g. 'work', 'ideas', 'todo', 'code')",
            }
        },
        "required": [],
    },
}

def _load_notes() -> list[dict]:
    if NOTES_FILE.exists():
        try:
            with open(NOTES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def _save_notes(notes: list[dict]):
    try:
        with open(NOTES_FILE, "w", encoding="utf-8") as f:
            json.dump(notes, f, indent=2, ensure_ascii=False)
    except Exception:
        pass

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "list").lower().strip()
    content = parameters.get("content", "").strip()
    tag = parameters.get("tag", "general").strip()

    notes = _load_notes()

    if action == "add" or (content and action not in ("search", "show_ui", "clear")):
        if not content:
            return "Sir, what would you like me to note down?"
        note_entry = {
            "id": int(time.time() * 1000),
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "tag": tag.upper(),
            "content": content
        }
        notes.append(note_entry)
        _save_notes(notes)
        msg = f"Saved note under [{tag.upper()}]: '{content[:50]}...'"
        if player:
            player.write_log(f"NOTE: {msg}")
        return f"Sir, I've recorded your note under [{tag.upper()}]."

    elif action == "show_ui":
        ui_script = Path(__file__).resolve().parent / "_notes_ui.py"
        if ui_script.exists():
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            msg = "Opened Smart Notes Cyber Dashboard."
        else:
            msg = f"You have {len(notes)} saved notes."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif action == "search":
        if not content:
            return "Sir, what keyword would you like to search for in your notes?"
        q = content.lower()
        matches = [n for n in notes if q in n.get("content", "").lower() or q in n.get("tag", "").lower()]
        if not matches:
            return f"No notes found matching '{content}'."
        summary = f"Found {len(matches)} matching notes:\n" + "\n".join(f"• [{m['tag']}] {m['content'][:60]}" for m in matches[:3])
        if player:
            player.write_log(f"SHAVIS: {summary}")
        return summary

    elif action == "clear":
        _save_notes([])
        return "Cleared all saved notes."

    else:
        # list
        if not notes:
            return "Sir, your scratchpad is currently empty. Tell me to take a note anytime."
        last_notes = notes[-3:]
        res = f"You have {len(notes)} notes. Here are the most recent:\n"
        for n in reversed(last_notes):
            res += f"• [{n['tag']}] {n['content']}\n"
        if player:
            player.write_log(f"SHAVIS: {res.strip()}")
        return res.strip()
