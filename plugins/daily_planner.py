"""
Daily Planner & Habit Streak Coach Plugin for SHAVIS.
Manages today's schedule time-blocks and recurring daily habit streaks.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
DATA_FILE = plugin_data("planner_data.json")

PLUGIN = {
    "name": "daily_planner",
    "description": (
        "Organizes daily schedule time-blocks and tracks daily habit streaks. "
        "Actions: 'plan_day', 'add_block', 'add_habit', 'check_habit', 'summary'. "
        "Trigger when user says 'plan my day', 'add 9am standup to schedule', 'track habit workout', or 'check off workout habit'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'plan_day', 'add_block', 'add_habit', 'check_habit', or 'summary'",
            },
            "title": {
                "type": "STRING",
                "description": "Time-block title or habit name",
            },
            "time_slot": {
                "type": "STRING",
                "description": "Optional time slot e.g. '09:00 - 10:00'",
            },
        },
        "required": ["action"],
    },
}


def _load() -> dict:
    if not DATA_FILE.exists():
        return {"blocks": {}, "habits": []}
    try:
        d = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("blocks", {})
            d.setdefault("habits", [])
            return d
    except Exception:
        pass
    return {"blocks": {}, "habits": []}


def _save(data: dict) -> None:
    DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "summary").strip().lower()
    title = (parameters.get("title") or "").strip()
    slot = (parameters.get("time_slot") or "Flexible").strip()
    today = time.strftime("%Y-%m-%d")

    data = _load()
    day_blocks = data["blocks"].setdefault(today, [])

    if action == "add_block":
        if not title:
            return "Specify the schedule block title."
        day_blocks.append({"time": slot, "title": title})
        _save(data)
        msg = f"Scheduled [{slot}] {title} for today."
        if player:
            player.write_log(f"PLANNER: {msg}")
        return msg

    if action == "add_habit":
        if not title:
            return "Specify the habit name to track."
        if any(h["name"].lower() == title.lower() for h in data["habits"]):
            return f"Habit '{title}' is already tracked."
        data["habits"].append({"name": title, "streak": 0, "last_date": ""})
        _save(data)
        return f"Added daily habit tracker: '{title}'."

    if action == "check_habit":
        if not title:
            return "Specify which habit you completed."
        q = title.lower()
        for h in data["habits"]:
            if q in h["name"].lower():
                if h.get("last_date") == today:
                    return f"Habit '{h['name']}' already checked off today (streak: {h['streak']} days)."
                h["streak"] = int(h.get("streak", 0)) + 1
                h["last_date"] = today
                _save(data)
                msg = f"Checked off '{h['name']}'! Current streak: {h['streak']} day(s)."
                if player:
                    player.write_log(f"HABIT: {msg}")
                return msg
        return f"No habit matched '{title}'."

    lines = [f"DAILY PLANNER — {today}"]
    lines.append("\nSchedule Blocks:")
    if day_blocks:
        for b in day_blocks:
            lines.append(f"• [{b['time']}] {b['title']}")
    else:
        lines.append("• No blocks scheduled yet for today.")

    lines.append("\nDaily Habits:")
    if data["habits"]:
        for h in data["habits"]:
            mark = "✓" if h.get("last_date") == today else "○"
            lines.append(f"  {mark} {h['name']} (streak: {h.get('streak', 0)}d)")
    else:
        lines.append("  No habits configured yet.")

    txt = "\n".join(lines)
    if player and hasattr(player, "show_content"):
        player.show_content(f"PLANNER · {today}", txt)
    return txt
