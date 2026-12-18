"""
Universal Media Playback Controller Plugin for SHAVIS.
Sends native OS media keys (play/pause, next, previous, stop, volume/mute).
"""
from __future__ import annotations

import ctypes
import platform
import subprocess

_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_STOP = 0xB2
_VK_MEDIA_PLAY_PAUSE = 0xB3
_VK_VOLUME_MUTE = 0xAD
_VK_VOLUME_DOWN = 0xAE
_VK_VOLUME_UP = 0xAF

PLUGIN = {
    "name": "media_controller",
    "description": (
        "Controls music/video media playback across Spotify, YouTube, VLC, and system players. "
        "Actions: 'play_pause', 'next', 'previous', 'stop', 'mute', 'volume_up', 'volume_down'. "
        "Trigger when user says 'pause the music', 'next song', 'previous track', 'resume playback'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'play_pause', 'next', 'previous', 'stop', 'mute', 'volume_up', or 'volume_down'",
            }
        },
        "required": ["action"],
    },
}


def _send_win_key(vk: int) -> None:
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "play_pause").strip().lower()
    sys_name = platform.system()

    win_map = {
        "play_pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled play/pause."),
        "play": (_VK_MEDIA_PLAY_PAUSE, "Toggled play/pause."),
        "pause": (_VK_MEDIA_PLAY_PAUSE, "Toggled play/pause."),
        "next": (_VK_MEDIA_NEXT_TRACK, "Skipped to next track."),
        "previous": (_VK_MEDIA_PREV_TRACK, "Went back to previous track."),
        "prev": (_VK_MEDIA_PREV_TRACK, "Went back to previous track."),
        "stop": (_VK_MEDIA_STOP, "Stopped media playback."),
        "mute": (_VK_VOLUME_MUTE, "Toggled system mute."),
        "volume_up": (_VK_VOLUME_UP, "Raised system volume."),
        "volume_down": (_VK_VOLUME_DOWN, "Lowered system volume."),
    }

    if action not in win_map:
        return f"Unknown media action '{action}'."

    vk, label = win_map[action]
    try:
        if sys_name == "Windows":
            _send_win_key(vk)
        elif sys_name == "Linux":
            pctl = {
                "play_pause": "play-pause", "play": "play", "pause": "pause",
                "next": "next", "previous": "previous", "prev": "previous", "stop": "stop",
            }.get(action)
            if pctl:
                subprocess.run(["playerctl", pctl], check=False)
        elif sys_name == "Darwin":
            if action in ("play_pause", "play", "pause"):
                subprocess.run(["osascript", "-e", 'tell application "Music" to playpause'], check=False)
            elif action == "next":
                subprocess.run(["osascript", "-e", 'tell application "Music" to next track'], check=False)
            elif action in ("previous", "prev"):
                subprocess.run(["osascript", "-e", 'tell application "Music" to previous track'], check=False)
    except Exception as e:
        return f"Media control failed: {e}"

    if player:
        player.write_log(f"MEDIA: {label}")
    return label
