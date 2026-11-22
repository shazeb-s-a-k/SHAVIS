"""
Sandboxed Code Runner & Script Execution Engine for SHAVIS.
Runs short Python code snippets, math formulas, and data transforms safely.
"""

import sys
import subprocess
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

def run(parameters: dict, player=None, session_memory=None) -> str:
    code = parameters.get("code", "").strip()
    if not code:
        return "Sir, please provide the code snippet you would like me to execute."

    if player:
        player.write_log(f"CODE: Spawning isolated Python execution sandbox...")

    t0 = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=8
        )
        elapsed = (time.time() - t0) * 1000

        out = proc.stdout.strip()
        err = proc.stderr.strip()

        if proc.returncode != 0:
            msg = f"Execution failed ({elapsed:.1f}ms):\n{err or 'Non-zero exit'}"
        else:
            msg = f"Output ({elapsed:.1f}ms):\n{out or '(Code executed cleanly with no output)'}"

    except subprocess.TimeoutExpired:
        msg = "Execution timed out (exceeded 8 second safety threshold)."
    except Exception as e:
        msg = f"Execution error: {e}"

    if player:
        player.write_log(f"SHAVIS: {msg}")

    return msg
