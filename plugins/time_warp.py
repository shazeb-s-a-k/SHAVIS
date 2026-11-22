"""
Time Warp & Global Chronometer Plugin for SHAVIS.
Provides world time zone queries, time difference calculation,
and precise chronometer telemetry.
"""

import time
from datetime import datetime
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
                "description": "City or timezone name (e.g. 'Tokyo', 'London', 'New York', 'Dubai', 'Sydney')",
            }
        },
        "required": ["city"],
    },
}

_ZONE_MAP = {
    "tokyo": "Asia/Tokyo",
    "japan": "Asia/Tokyo",
    "london": "Europe/London",
    "uk": "Europe/London",
    "new york": "America/New_York",
    "nyc": "America/New_York",
    "los angeles": "America/Los_Angeles",
    "california": "America/Los_Angeles",
    "san francisco": "America/Los_Angeles",
    "dubai": "Asia/Dubai",
    "paris": "Europe/Paris",
    "berlin": "Europe/Berlin",
    "sydney": "Australia/Sydney",
    "singapore": "Asia/Singapore",
    "mumbai": "Asia/Kolkata",
    "delhi": "Asia/Kolkata",
    "india": "Asia/Kolkata",
    "toronto": "America/Toronto",
    "chicago": "America/Chicago",
}

def run(parameters: dict, player=None, session_memory=None) -> str:
    city_input = (parameters.get("city") or "tokyo").lower().strip()
    
    tz_name = _ZONE_MAP.get(city_input)
    if not tz_name:
        # fuzzy match
        for k, v in _ZONE_MAP.items():
            if k in city_input or city_input in k:
                tz_name = v
                break

    if not tz_name:
        tz_name = "UTC"

    try:
        tz = zoneinfo.ZoneInfo(tz_name)
        now_tz = datetime.now(tz)
        time_str = now_tz.strftime("%I:%M %p")
        date_str = now_tz.strftime("%A, %b %d, %Y")
        utc_offset = now_tz.strftime("%z")
        
        msg = f"In {city_input.title()} ({tz_name}), the current time is {time_str} on {date_str} (UTC {utc_offset[:3]}:{utc_offset[3:]})."
    except Exception as e:
        msg = f"Could not compute timezone for {city_input}: {e}"

    if player:
        player.write_log(f"CHRONO: {msg}")

    return msg
