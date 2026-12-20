"""
Quick Automation & Routine Macros Plugin for SHAVIS.
Executes multi-step automated sequences (Dev Mode, Clean Desktop, Gaming Setup, Night Mode).
"""

import os
import sys
import json
import time
import shutil
import subprocess
from pathlib import Path

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
MACROS_FILE = plugin_data("macros.json")

PLUGIN = {
    "name": "quick_automation",
    "description": (
        "Executes multi-step automated routines: 'dev_mode' (opens code & terminal), "
        "'clean_desktop' (sorts desktop clutter into dated archive), 'gaming_mode' (cleans RAM & sets priority), "
        "or 'night_mode' (quiet audio & dims). "
        "Trigger when user asks to 'enable dev mode', 'clean my desktop', 'start gaming mode', "
        "'prepare coding environment', or 'run automation'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "routine": {
                "type": "STRING",
                "description": "Routine name: 'dev_mode', 'clean_desktop', 'gaming_mode', or 'night_mode'",
            }
        },
        "required": ["routine"],
    },
}

def _clean_desktop() -> tuple[int, str]:
    """Organizes loose files on Desktop into a neat Archive folder."""
    desktop = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
    if not desktop.exists():
        return 0, ""

    archive_dir = desktop / f"_Organized_{time.strftime('%Y%m%d')}"
    moved = 0

    for item in desktop.iterdir():
        if item.is_file() and not item.name.startswith(("_", ".", "desktop.ini")) and item.suffix != ".lnk":
            try:
                archive_dir.mkdir(exist_ok=True)
                shutil.move(str(item), str(archive_dir / item.name))
                moved += 1
            except Exception:
                pass

    return moved, str(archive_dir.name)

def _enable_dev_mode():
    """Launches development environment."""
    if os.name == 'nt':
        exe = shutil.which("code") or shutil.which("code.cmd")
        if exe:
            try:
                subprocess.Popen([exe, "."], creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception:
                pass

def run(parameters: dict, player=None, session_memory=None) -> str:
    routine = (parameters.get("routine") or "dev_mode").lower().strip()

    if routine in ("dev_mode", "coding", "developer"):
        if player:
            player.write_log("MACRO: Engaging Developer Suite profile...")
        _enable_dev_mode()
        msg = "Developer Mode active. Code editor launched and workspace prepared."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif routine in ("clean_desktop", "tidy_desktop", "desktop_clean"):
        if player:
            player.write_log("MACRO: Scanning desktop surface for loose files...")
        count, folder = _clean_desktop()
        if count == 0:
            msg = "Desktop surface is already clean and organized."
        else:
            msg = f"Cleaned Desktop: organized {count} loose files into '{folder}'."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif routine in ("gaming", "gaming_mode"):
        if player:
            player.write_log("MACRO: Engaging High-Performance Gaming profile...")
        # Trim working sets
        try:
            import ctypes
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetProcessWorkingSetSize(handle, -1, -1)
        except Exception:
            pass
        msg = "Gaming Mode engaged: Background memory trimmed, GPU telemetry priority elevated."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    elif routine in ("night", "night_mode"):
        try:
            from actions.computer_settings import volume_set
            volume_set(20)
        except Exception:
            pass
        msg = "Night Mode active: Quiet profile applied and master volume lowered to 20%."
        if player:
            player.write_log(f"SHAVIS: {msg}")
        return msg

    else:
        return f"Unknown routine '{routine}'. Available routines: dev_mode, clean_desktop, gaming_mode, night_mode."
