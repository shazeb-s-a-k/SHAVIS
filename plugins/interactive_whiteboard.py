import os
import sys
import json
import subprocess
from pathlib import Path

PLUGIN = {
    "name": "interactive_whiteboard",
    "version": "1.0",
    "description": "Controls the interactive whiteboard. IMPORTANT: DO NOT use the 'open' action unless the user explicitly asks to open or show the whiteboard. To read what is on the board, use the 'read' action directly without opening it first.",
    "author": "Antigravity",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "string", 
                "enum": ["open", "draw_shape", "write_text", "clear", "read"],
                "description": "The action to perform."
            },
            "shape_type": {
                "type": "string", 
                "enum": ["rectangle", "circle", "line"],
                "description": "Required for 'draw_shape'."
            },
            "x1": {"type": "integer", "description": "Start X (or center X for circle)"},
            "y1": {"type": "integer", "description": "Start Y (or center Y for circle)"},
            "x2": {"type": "integer", "description": "End X (or radius for circle)"},
            "y2": {"type": "integer", "description": "End Y (ignored for circle)"},
            "text": {"type": "string", "description": "Required for 'write_text'."},
            "color": {"type": "string", "description": "Color name or hex code (e.g. 'cyan', '#ff0000')"},
            "size": {"type": "integer", "description": "Font size (e.g. 24)"}
        },
        "required": ["action"]
    }
}

from core.paths import ensure_migrated, plugin_data

ensure_migrated()
STATE_FILE = plugin_data("whiteboard_state.json")
UI_SCRIPT = Path(__file__).parent / "_whiteboard_ui.py"

def _ensure_state():
    if not STATE_FILE.exists():
        STATE_FILE.write_text(json.dumps([]))

def _append_item(item):
    _ensure_state()
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = []
    data.append(item)
    STATE_FILE.write_text(json.dumps(data, indent=2))

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = parameters.get("action")

    if action == "open":
        _ensure_state()
        import psutil
        is_running = False
        for p in psutil.process_iter(['cmdline']):
            try:
                cmd = p.info['cmdline']
                if cmd and any("_whiteboard_ui.py" in arg for arg in cmd):
                    is_running = True
                    break
            except Exception:
                pass
        if not is_running:
            args = [sys.executable, "--run-script", str(UI_SCRIPT)] if getattr(sys, "frozen", False) else [sys.executable, str(UI_SCRIPT)]
            subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        return "Whiteboard opened successfully. You can now use the read action to see what's on it."

    elif action == "draw_shape":
        _append_item({
            "type": "shape",
            "shape": parameters.get("shape_type"),
            "x1": parameters.get("x1", 0),
            "y1": parameters.get("y1", 0),
            "x2": parameters.get("x2", 100),
            "y2": parameters.get("y2", 100),
            "color": parameters.get("color", "cyan")
        })
        return f"Drew {parameters.get('shape_type')}."

    elif action == "write_text":
        _append_item({
            "type": "text",
            "text": parameters.get("text", ""),
            "x": parameters.get("x1", 0),
            "y": parameters.get("y1", 0),
            "color": parameters.get("color", "cyan"),
            "size": parameters.get("size", 24)
        })
        return "Wrote text."

    elif action == "clear":
        STATE_FILE.write_text("[]")
        return "Board cleared."

    elif action == "read":
        _ensure_state()
        try:
            items = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if not items:
                return "The whiteboard JSON memory is completely blank. If the user says they wrote or drew something, they drew it manually by hand on the screen! You CANNOT read hand-drawn scribbles through this tool. You MUST use the 'screen_process' tool (angle: whiteboard) immediately to look directly at the whiteboard canvas to see their handwriting."
            return f"Whiteboard JSON contents: {json.dumps(items)}\n\nIMPORTANT INSTRUCTION: This JSON ONLY contains digitally typed shapes and text! It DOES NOT contain hand-drawn scribbles from the user! If the user says they wrote or drew something, they drew it by hand! You MUST use the 'screen_process' tool (angle: whiteboard) immediately to look directly at the whiteboard canvas to see their handwriting."
        except Exception as e:
            return f"Error reading whiteboard: {e}"

    return f"Unknown action: {action}"
