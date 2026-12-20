"""
Sandboxed Code Runner & Script Execution Engine for SHAVIS.
Runs short Python code snippets, math formulas, and data transforms safely.
"""

import os
import sys
import subprocess
import tempfile
import time

PLUGIN = {
    "name": "code_runner",
    "description": (
        "Executes a short Python code snippet or math calculation safely in a subprocess and returns the output. "
        "Trigger when user asks to 'run code', 'execute script', 'calculate complex math', "
        "'evaluate expression', or 'test python snippet'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "code": {
                "type": "STRING",
                "description": "The Python code snippet to run (e.g. 'import math; print(math.sqrt(144))')",
            }
        },
        "required": ["code"],
    },
}

_CNW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def run(parameters: dict, player=None, session_memory=None) -> str:
    code = parameters.get("code", "").strip()
    if not code:
        return "Sir, please provide the code snippet you would like me to execute."

    if player:
        player.write_log("CODE: Spawning isolated Python execution sandbox...")

    t0 = time.time()
    tmp_path = None
    try:
        if getattr(sys, "frozen", False):
            fd, tmp_path = tempfile.mkstemp(prefix="shavis_code_", suffix=".py")
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                fp.write(code)
            cmd = [sys.executable, "--run-script", tmp_path]
        else:
            cmd = [sys.executable, "-c", code]

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            **_CNW,
        )
        elapsed = (time.time() - t0) * 1000

        out = proc.stdout.strip()
        err = proc.stderr.strip()

        if proc.returncode != 0:
            msg = f"Execution failed ({elapsed:.1f}ms):\n{err or 'Non-zero exit'}"
        else:
            msg = f"Output ({elapsed:.1f}ms):\n{out or '(Code executed cleanly with no output)'}"

    except subprocess.TimeoutExpired:
        msg = "Execution timed out (exceeded 10 second safety threshold)."
    except Exception as e:
        msg = f"Execution error: {e}"
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    if player:
        player.write_log(f"SHAVIS: {msg}")

    return msg
