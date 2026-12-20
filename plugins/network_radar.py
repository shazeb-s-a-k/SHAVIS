"""
Network Radar & Cyber Connectivity Scanner Plugin for SHAVIS.
Measures ping latency, detects local & public IP, audits active listening ports,
and verifies connection stability.
"""

import os
import sys
import time
import socket
import urllib.request
import subprocess

PLUGIN = {
    "name": "network_radar",
    "description": (
        "Diagnoses network health, measures ping latency, resolves local/public IP, "
        "and checks active ports. "
        "Trigger when user asks to 'check ping', 'network status', 'what is my ip', "
        "'scan ports', 'internet speed', or 'test connection'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'ping' (latency test), 'ip' (ip addresses), 'ports' (listening ports), or 'full' (all)",
            },
            "host": {
                "type": "STRING",
                "description": "Target host or domain to ping/check (default: 8.8.8.8 or google.com)",
            }
        },
        "required": [],
    },
}

_CNW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def _ping_host(host: str = "8.8.8.8", count: int = 3) -> tuple[bool, float]:
    """Pings a target host and returns (success, avg_ms)."""
    param = "-n" if os.name == 'nt' else "-c"
    cmd = ["ping", param, str(count), host]
    try:
        t0 = time.time()
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=8, **_CNW)
        elapsed = (time.time() - t0) * 1000 / count
        if res.returncode == 0:
            # Parse output for time=XXms
            import re
            times = [float(x) for x in re.findall(r"(?:time[=<]|Zeit=)(\d+(?:\.\d+)?)ms", res.stdout, re.I)]
            if times:
                return True, sum(times) / len(times)
            return True, elapsed
    except Exception:
        pass
    return False, 0.0

def _get_ips() -> tuple[str, str]:
    """Returns (local_ip, public_ip)."""
    local_ip = "127.0.0.1"
    public_ip = "Offline"
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        pass

    ctx = None
    try:
        from core import tls
        ctx = tls.context()
    except Exception:
        pass

    for url in ("https://api.ipify.org", "https://icanhazip.com"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SHAVIS-NetRadar/1.0"})
            with urllib.request.urlopen(req, timeout=4, context=ctx) as resp:
                val = resp.read().decode("utf-8", errors="ignore").strip()
                if val:
                    public_ip = val
                    break
        except Exception:
            continue

    return local_ip, public_ip

def _get_listening_ports(limit: int = 6) -> list[int]:
    """Returns a list of local listening TCP ports."""
    ports = set()
    try:
        import psutil
        for c in psutil.net_connections(kind='tcp'):
            if c.status == psutil.CONN_LISTEN and c.laddr:
                ports.add(c.laddr.port)
    except Exception:
        if os.name == 'nt':
            try:
                out = subprocess.run(["netstat", "-an", "-p", "tcp"], capture_output=True, text=True, timeout=4, **_CNW).stdout
                import re
                for m in re.finditer(r":(\d+)\s+.*LISTENING", out):
                    ports.add(int(m.group(1)))
            except Exception:
                pass
    return sorted(list(ports))[:limit]

def run(parameters: dict, player=None, session_memory=None) -> str:
    raw_action = (parameters.get("action") or "full").lower().strip()
    _aliases = {
        "ping": "ping", "latency": "ping", "speed": "ping", "test": "ping",
        "ip": "ip", "public_ip": "ip", "local_ip": "ip", "ip_address": "ip", "my_ip": "ip",
        "ports": "ports", "port": "ports", "scan": "ports", "scan_ports": "ports",
        "full": "full", "all": "full", "status": "full",
    }
    action = _aliases.get(raw_action, "full")
    target_host = parameters.get("host") or "8.8.8.8"

    if player:
        player.write_log(f"SYS: Sweeping network telemetry (target: {target_host})...")

    results = []

    if action in ("ping", "full"):
        success, latency = _ping_host(target_host)
        if success:
            results.append(f"Ping to {target_host}: {latency:.1f} ms (Optimal)")
        else:
            results.append(f"Ping to {target_host}: Unreachable (Packet Drop)")

    if action in ("ip", "full"):
        loc, pub = _get_ips()
        results.append(f"Local IP: {loc} | Public IP: {pub}")

    if action in ("ports", "full"):
        ports = _get_listening_ports()
        if ports:
            ports_str = ", ".join(str(p) for p in ports)
            results.append(f"Listening Ports: [{ports_str}]")

    summary = "Network Radar: " + " · ".join(results)
    if player:
        player.write_log(f"SHAVIS: {summary}")

    return summary
