"""
Process & Resource Guard Plugin for SHAVIS.
Inspects top CPU/RAM processes, searches running apps, and safely terminates user processes.
"""
from __future__ import annotations

import psutil

_PROTECTED = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "winlogon.exe",
    "dwm.exe", "explorer.exe", "audiodg.exe", "fontdrvhost.exe",
}

PLUGIN = {
    "name": "process_guard",
    "description": (
        "Inspects active system processes by CPU or RAM usage, searches for a specific process, "
        "or terminates a stuck user application. Actions: 'top_cpu', 'top_ram', 'find', or 'kill'. "
        "Trigger when user asks 'what is using my CPU', 'top RAM apps', 'is chrome running', or 'kill notepad'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'top_cpu', 'top_ram', 'find', or 'kill'",
            },
            "target": {
                "type": "STRING",
                "description": "Process name or PID (for 'find' or 'kill')",
            },
        },
        "required": ["action"],
    },
}


def _collect() -> list[dict]:
    # Prime cpu_percent across processes cleanly
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            p.cpu_percent(interval=None)
            procs.append(p)
        except Exception:
            pass
    psutil.cpu_percent(interval=0.12)
    rows = []
    for p in procs:
        try:
            info = p.info
            cpu = p.cpu_percent(interval=None)
            mem_mb = (info["memory_info"].rss / (1024 * 1024)) if info.get("memory_info") else 0.0
            name = info.get("name") or "?"
            if name.lower() == "system idle process":
                continue
            rows.append({"pid": info["pid"], "name": name, "cpu": cpu, "ram_mb": mem_mb})
        except Exception:
            pass
    return rows


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "top_ram").strip().lower()
    target = (parameters.get("target") or "").strip()

    if action == "find":
        if not target:
            return "Specify a process name or PID to search for."
        q = target.lower()
        matches = []
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            try:
                name = p.info.get("name") or ""
                if q in name.lower() or q == str(p.info["pid"]):
                    mb = (p.info["memory_info"].rss / (1024 * 1024)) if p.info.get("memory_info") else 0.0
                    matches.append(f"{name} (PID {p.info['pid']}, {mb:.0f} MB)")
            except Exception:
                pass
        if not matches:
            return f"No running process found matching '{target}'."
        msg = "Found processes:\n" + "\n".join(f"• {m}" for m in matches[:8])
        if player:
            player.write_log(f"PROC: {len(matches)} match(es) for '{target}'.")
        return msg

    if action == "kill":
        if not target:
            return "Specify the process name or PID to close."
        q = target.lower()
        killed = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                name = p.info.get("name") or ""
                pid = p.info["pid"]
                if q == str(pid) or q in name.lower():
                    if name.lower() in _PROTECTED or pid <= 4:
                        return f"Refused to terminate protected OS process: {name} (PID {pid})."
                    p.terminate()
                    killed.append(f"{name} ({pid})")
            except Exception:
                pass
        if not killed:
            return f"No running application matched '{target}'."
        msg = f"Terminated: {', '.join(killed[:6])}."
        if player:
            player.write_log(f"PROC: {msg}")
        return msg

    rows = _collect()
    if action == "top_cpu":
        rows.sort(key=lambda r: r["cpu"], reverse=True)
        lines = ["Top CPU Processes:"]
        for r in rows[:6]:
            lines.append(f"• {r['name']} (PID {r['pid']}): {r['cpu']:.1f}% CPU · {r['ram_mb']:.0f} MB")
    else:
        rows.sort(key=lambda r: r["ram_mb"], reverse=True)
        lines = ["Top Memory Processes:"]
        for r in rows[:6]:
            lines.append(f"• {r['name']} (PID {r['pid']}): {r['ram_mb']:.0f} MB · {r['cpu']:.1f}% CPU")

    msg = "\n".join(lines)
    if player:
        player.write_log(f"PROC: {lines[0]} scanned.")
    return msg
