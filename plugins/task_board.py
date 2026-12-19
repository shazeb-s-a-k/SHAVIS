"""
Persistent Task Board & To-Do Manager Plugin for SHAVIS.
Supports adding, completing, listing, deleting tasks, and opening a floating HUD board.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
DATA_FILE = plugin_data("tasks_data.json")

PLUGIN = {
    "name": "task_board",
    "description": (
        "Manages the user's persistent personal task board and daily to-do list. "
        "Actions: 'add' (create task), 'list' (view tasks), 'complete' (mark task done), "
        "'delete' (remove task), 'clear_done' (purge completed), or 'show_ui' (open floating HUD). "
        "Trigger when user says 'add a task', 'what are my tasks', 'mark task done', or 'open task board'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'add', 'list', 'complete', 'delete', 'clear_done', or 'show_ui'",
            },
            "title": {
                "type": "STRING",
                "description": "Task title or search keyword (for 'add', 'complete', 'delete')",
            },
            "priority": {
                "type": "STRING",
                "description": "Optional priority for 'add': 'HIGH', 'MED', or 'LOW' (default 'MED')",
            },
        },
        "required": ["action"],
    },
}


def _load_tasks() -> list[dict]:
    if not DATA_FILE.exists():
        return []
    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_tasks(tasks: list[dict]) -> None:
    DATA_FILE.write_text(json.dumps(tasks, indent=2, ensure_ascii=False), encoding="utf-8")


def _find_idx(tasks: list[dict], query: str) -> int:
    q = (query or "").strip().lower()
    if not q:
        return -1
    if q.isdigit():
        idx = int(q) - 1
        if 0 <= idx < len(tasks):
            return idx
    for i, t in enumerate(tasks):
        if q in str(t.get("title", "")).lower():
            return i
    return -1


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "list").strip().lower()
    title = (parameters.get("title") or "").strip()
    priority = (parameters.get("priority") or "MED").strip().upper()
    if priority not in ("HIGH", "MED", "LOW"):
        priority = "MED"

    tasks = _load_tasks()

    if action == "show_ui":
        ui_script = Path(__file__).resolve().parent / "_tasks_ui.py"
        if ui_script.exists():
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=flags)
            msg = "Opened the interactive Task Board HUD."
        else:
            msg = f"You have {sum(1 for t in tasks if not t.get('done'))} pending tasks."
        if player:
            player.write_log(f"TASKS: {msg}")
        return msg

    if action == "add":
        if not title:
            return "Please tell me what task to add."
        entry = {
            "id": int(time.time() * 1000),
            "title": title,
            "priority": priority,
            "done": False,
            "created": time.strftime("%Y-%m-%d %H:%M"),
        }
        tasks.insert(0, entry)
        _save_tasks(tasks)
        msg = f"Added [{priority}] task: '{title}'."
        if player:
            player.write_log(f"TASKS: {msg}")
        return msg

    if action == "complete":
        idx = _find_idx(tasks, title)
        if idx < 0:
            return f"Could not find a task matching '{title}'."
        tasks[idx]["done"] = True
        _save_tasks(tasks)
        msg = f"Marked complete: '{tasks[idx]['title']}'."
        if player:
            player.write_log(f"TASKS: {msg}")
        return msg

    if action == "delete":
        idx = _find_idx(tasks, title)
        if idx < 0:
            return f"Could not find a task matching '{title}'."
        removed = tasks.pop(idx)
        _save_tasks(tasks)
        msg = f"Removed task: '{removed.get('title', '')}'."
        if player:
            player.write_log(f"TASKS: {msg}")
        return msg

    if action == "clear_done":
        before = len(tasks)
        tasks = [t for t in tasks if not t.get("done")]
        _save_tasks(tasks)
        removed_n = before - len(tasks)
        msg = f"Cleared {removed_n} completed task(s)."
        if player:
            player.write_log(f"TASKS: {msg}")
        return msg

    # Default: list
    if not tasks:
        return "Your task board is currently empty."
    pending = [t for t in tasks if not t.get("done")]
    done = [t for t in tasks if t.get("done")]
    lines = [f"Pending ({len(pending)}), Completed ({len(done)}):"]
    for i, t in enumerate(pending[:8], 1):
        lines.append(f"{i}. [{t.get('priority', 'MED')}] {t.get('title', '')}")
    if len(pending) > 8:
        lines.append(f"...and {len(pending) - 8} more pending tasks.")
    msg = "\n".join(lines)
    if player:
        player.write_log(f"TASKS: {len(pending)} pending, {len(done)} done.")
    return msg
