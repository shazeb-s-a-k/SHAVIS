"""core/cloud.py — Lightweight compatibility facade for Mark-LVIII / Academy modules.

Delegates MET Norway weather and timezone helpers to core.weather_met so tools
and Academy plugins expecting `from core import cloud; cloud.forecast_days(...)`
work seamlessly in SHAVIS SI desktop mode without a separate relay server.
"""
from __future__ import annotations

from core.weather_met import (
    WEATHER_CREDIT,
    forecast_days,
    weather_today,
    user_tz,
    user_now,
    place_of,
)

__all__ = [
    "WEATHER_CREDIT",
    "forecast_days",
    "weather_today",
    "user_tz",
    "user_now",
    "place_of",
]
