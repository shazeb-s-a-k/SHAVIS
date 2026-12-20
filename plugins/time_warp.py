"""
Time Warp & Global Chronometer Plugin for SHAVIS.
Provides world time zone queries, time difference calculation,
and precise chronometer telemetry.
"""

import re
import time
from datetime import datetime, timedelta, timezone
import zoneinfo

PLUGIN = {
    "name": "time_warp",
    "description": (
        "Calculates world clock time, time difference between cities, and global time zones. "
        "Trigger when user asks 'what time is it in Tokyo', 'time in New York', "
        "'time difference between London and Tokyo', or 'world clock'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {
                "type": "STRING",
                "description": "City, country, or comparison like 'London and Tokyo' (e.g. 'Tokyo', 'London', 'New York', 'Dubai', 'Istanbul')",
            },
            "compare_city": {
                "type": "STRING",
                "description": "Optional second city to compute exact hour difference against",
            },
        },
        "required": ["city"],
    },
}

_ZONE_MAP = {
    "tokyo": ("Asia/Tokyo", 9.0),
    "japan": ("Asia/Tokyo", 9.0),
    "seoul": ("Asia/Seoul", 9.0),
    "korea": ("Asia/Seoul", 9.0),
    "london": ("Europe/London", 0.0),
    "uk": ("Europe/London", 0.0),
    "istanbul": ("Europe/Istanbul", 3.0),
    "ankara": ("Europe/Istanbul", 3.0),
    "turkey": ("Europe/Istanbul", 3.0),
    "new york": ("America/New_York", -5.0),
    "nyc": ("America/New_York", -5.0),
    "los angeles": ("America/Los_Angeles", -8.0),
    "california": ("America/Los_Angeles", -8.0),
    "san francisco": ("America/Los_Angeles", -8.0),
    "seattle": ("America/Los_Angeles", -8.0),
    "chicago": ("America/Chicago", -6.0),
    "toronto": ("America/Toronto", -5.0),
    "dubai": ("Asia/Dubai", 4.0),
    "uae": ("Asia/Dubai", 4.0),
    "abu dhabi": ("Asia/Dubai", 4.0),
    "riyadh": ("Asia/Riyadh", 3.0),
    "saudi": ("Asia/Riyadh", 3.0),
    "cairo": ("Africa/Cairo", 2.0),
    "paris": ("Europe/Paris", 1.0),
    "berlin": ("Europe/Berlin", 1.0),
    "frankfurt": ("Europe/Berlin", 1.0),
    "zurich": ("Europe/Zurich", 1.0),
    "rome": ("Europe/Rome", 1.0),
    "madrid": ("Europe/Madrid", 1.0),
    "amsterdam": ("Europe/Amsterdam", 1.0),
    "moscow": ("Europe/Moscow", 3.0),
    "sydney": ("Australia/Sydney", 10.0),
    "melbourne": ("Australia/Melbourne", 10.0),
    "auckland": ("Pacific/Auckland", 12.0),
    "singapore": ("Asia/Singapore", 8.0),
    "hong kong": ("Asia/Hong_Kong", 8.0),
    "beijing": ("Asia/Shanghai", 8.0),
    "shanghai": ("Asia/Shanghai", 8.0),
    "china": ("Asia/Shanghai", 8.0),
    "bangkok": ("Asia/Bangkok", 7.0),
    "jakarta": ("Asia/Jakarta", 7.0),
    "mumbai": ("Asia/Kolkata", 5.5),
    "delhi": ("Asia/Kolkata", 5.5),
    "new delhi": ("Asia/Kolkata", 5.5),
    "bangalore": ("Asia/Kolkata", 5.5),
    "bengaluru": ("Asia/Kolkata", 5.5),
    "india": ("Asia/Kolkata", 5.5),
    "karachi": ("Asia/Karachi", 5.0),
    "lahore": ("Asia/Karachi", 5.0),
    "islamabad": ("Asia/Karachi", 5.0),
    "pakistan": ("Asia/Karachi", 5.0),
    "dhaka": ("Asia/Dhaka", 6.0),
    "sao paulo": ("America/Sao_Paulo", -3.0),
    "mexico city": ("America/Mexico_City", -6.0),
    "utc": ("UTC", 0.0),
    "gmt": ("UTC", 0.0),
}


def _resolve_tz(city_input: str) -> tuple[str, object]:
    key = city_input.lower().strip()
    meta = _ZONE_MAP.get(key)
    if not meta:
        for k, v in _ZONE_MAP.items():
            if k in key or key in k:
                meta = v
                break
    tz_name, std_hours = meta if meta else (city_input.strip() or "UTC", 0.0)
    try:
        return tz_name, zoneinfo.ZoneInfo(tz_name)
    except Exception:
        return tz_name, timezone(timedelta(hours=std_hours))


def run(parameters: dict, player=None, session_memory=None) -> str:
    city_input = (parameters.get("city") or "tokyo").strip()
    compare_city = (parameters.get("compare_city") or "").strip()

    if not compare_city:
        m = re.match(r"^\s*(.+?)\s+(?:and|vs|to|with)\s+(.+?)\s*$", city_input, re.I)
        if m:
            city_input, compare_city = m.group(1), m.group(2)

    tz_name, tz = _resolve_tz(city_input)
    now_tz = datetime.now(tz)
    time_str = now_tz.strftime("%I:%M %p")
    date_str = now_tz.strftime("%A, %b %d, %Y")
    utc_offset = now_tz.strftime("%z") or "+0000"

    if compare_city:
        tz2_name, tz2 = _resolve_tz(compare_city)
        now2 = datetime.now(tz2)
        off1 = (now_tz.utcoffset() or timedelta(0)).total_seconds() / 3600.0
        off2 = (now2.utcoffset() or timedelta(0)).total_seconds() / 3600.0
        diff = off2 - off1
        sign = "+" if diff >= 0 else ""
        msg = (
            f"{city_input.title()} ({tz_name}): {time_str} (UTC {utc_offset[:3]}:{utc_offset[3:]}) | "
            f"{compare_city.title()} ({tz2_name}): {now2.strftime('%I:%M %p')} "
            f"({sign}{diff:g}h relative to {city_input.title()})."
        )
    else:
        msg = (
            f"In {city_input.title()} ({tz_name}), the current time is {time_str} "
            f"on {date_str} (UTC {utc_offset[:3]}:{utc_offset[3:]})."
        )

    if player:
        player.write_log(f"CHRONO: {msg}")

    return msg
