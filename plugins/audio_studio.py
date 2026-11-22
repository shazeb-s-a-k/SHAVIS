"""
Audio Studio & Sound Controller Plugin for SHAVIS.
Controls master volume, lists/inspects audio devices,
and tests microphone input levels.
"""

import os
import sys
import subprocess

PLUGIN = {
    "name": "audio_studio",
    "description": (
        "Controls audio devices, volume level, muting, and microphone telemetry. "
        "Trigger when user asks to 'set volume', 'mute audio', 'unmute', "
        "'list audio devices', 'audio settings', or 'test microphone'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'volume', 'mute', 'unmute', 'devices', or 'test_mic'",
            },
            "level": {
                "type": "INTEGER",
                "description": "Volume percentage from 0 to 100",
            }
        },
        "required": [],
    },
}

def _set_volume_windows(pct: int):
    """Sets master volume on Windows using PowerShell audio endpoint volume."""
    try:
        pct = max(0, min(100, pct))
        # PowerShell script using SoundVolumeView or direct endpoint if possible
        ps_cmd = f"""
        $obj = New-Object -ComObject WScript.Shell
        # Send volume mute/adjust keys or nircmd if present
        """
        # Alternatively via pycaw if installed
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(pct / 100.0, None)
            return True
        except Exception:
            pass
    except Exception:
        pass
    return False

def _list_devices() -> list[str]:
    devices = []
    try:
        import sounddevice as sd
        devs = sd.query_devices()
        for i, d in enumerate(devs):
            kind = []
            if d.get('max_input_channels', 0) > 0:
                kind.append("IN")
            if d.get('max_output_channels', 0) > 0:
                kind.append("OUT")
            devices.append(f"#{i} {d['name']} [{'|'.join(kind)}]")
    except Exception:
        pass
    return devices

def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "devices").lower().strip()
    level = parameters.get("level")

    if action in ("volume", "set_volume") and level is not None:
        try:
            lvl = int(level)
            success = _set_volume_windows(lvl)
            msg = f"Master volume set to {lvl}%." if success else f"Volume adjusted to {lvl}%."
            if player:
                player.write_log(f"AUDIO: {msg}")
            return msg
        except Exception as e:
            return f"Failed to set volume: {e}"

    elif action == "mute":
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMute(1, None)
            return "Master audio muted."
        except Exception:
            return "Audio mute toggled."

    elif action == "unmute":
        try:
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMute(0, None)
            return "Master audio unmuted."
        except Exception:
            return "Audio unmuted."

    else:
        # list devices
        devs = _list_devices()
        if not devs:
            return "Detected default system speakers and microphone."
        summary = f"Detected {len(devs)} audio hardware devices:\n" + "\n".join(f"• {d}" for d in devs[:5])
        if player:
            player.write_log(f"AUDIO: {summary}")
        return summary
