"""
Neural Focus Mode & Pomodoro Protocol Plugin for SHAVIS.
Provides timed focus sprints, productivity statistics,
and an optional futuristic glowing HUD countdown widget.
"""

import os
import sys
import json
import time
import subprocess
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
STATE_FILE = plugin_data("focus_state.json")

PLUGIN = {
    "name": "focus_mode",
    "description": (
        "Starts or stops a Pomodoro distraction-free focus sprint, checks remaining time, "
        "or displays the floating HUD focus countdown widget. "
        "Trigger when user asks to 'start focus mode', 'start pomodoro', 'how much focus time left', "
        "'stop focus', or 'set 25 minute timer'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'start', 'stop', 'status', or 'show_ui'",
            },
            "minutes": {
                "type": "INTEGER",
                "description": "Duration in minutes (default: 25)",
            }
        },
        "required": [],
    },
}

def _load_state() -> dict:
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"active": False, "start_time": 0, "duration_sec": 1500, "sessions_completed": 0}

def _save_state(state: dict):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "start").lower().strip()
    minutes = parameters.get("minutes") or 25
    try:
        minutes = int(minutes)
    except Exception:
        minutes = 25

    state = _load_state()
    now = time.time()

    if action == "start":
        duration_sec = minutes * 60
        state["active"] = True
        state["start_time"] = now
        state["duration_sec"] = duration_sec
        _save_state(state)

        # Launch UI HUD
        ui_script = Path(__file__).resolve().parent / "_focus_ui.py"
        if ui_script.exists():
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

        msg = f"Neural Focus protocol engaged for {minutes} minutes. Zero distractions mode active."
        if player:
            player.write_log(f"FOCUS: [ACTIVE] {minutes}m timer started.")
        return msg

    elif action == "stop":
        if not state.get("active"):
            return "Sir, no focus session was active."
        state["active"] = False
        _save_state(state)
        msg = "Focus session disengaged."
        if player:
            player.write_log("FOCUS: Session stopped by user.")
        return msg

    elif action == "status":
        if not state.get("active"):
            completed = state.get("sessions_completed", 0)
            return f"No active focus sprint. You have completed {completed} focus sessions today."
        elapsed = now - state.get("start_time", now)
        remaining = max(0, state.get("duration_sec", 1500) - elapsed)
        rem_min = int(remaining // 60)
        rem_sec = int(remaining % 60)
        return f"Focus sprint in progress: {rem_min:02d}:{rem_sec:02d} remaining."

    else:
        # show_ui
        ui_script = Path(__file__).resolve().parent / "_focus_ui.py"
        if ui_script.exists():
            args = [sys.executable, "--run-script", str(ui_script)] if getattr(sys, "frozen", False) else [sys.executable, str(ui_script)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            return "Opened Neural Focus HUD timer."
        return f"Focus status: {action}"
