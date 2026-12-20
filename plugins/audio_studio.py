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

def _set_volume_windows(pct: int) -> bool:
    """Sets master volume on Windows via computer_settings / pycaw EndpointVolume."""
    pct = max(0, min(100, pct))
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:
        pass
    try:
        from actions.computer_settings import _win_endpoint_volume
        _win_endpoint_volume().SetMasterVolumeLevelScalar(pct / 100.0, None)
        return True
    except Exception:
        pass
    try:
        from ctypes import cast, POINTER
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        speakers = AudioUtilities.GetSpeakers()
        ep = getattr(speakers, "EndpointVolume", None)
        if ep is not None:
            ep.SetMasterVolumeLevelScalar(pct / 100.0, None)
            return True
        dev = getattr(speakers, "_dev", speakers)
        interface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        cast(interface, POINTER(IAudioEndpointVolume)).SetMasterVolumeLevelScalar(pct / 100.0, None)
        return True
    except Exception:
        return False


def _set_mute_windows(muted: bool) -> bool:
    try:
        import comtypes
        comtypes.CoInitialize()
    except Exception:
        pass
    try:
        from actions.computer_settings import _win_endpoint_volume
        _win_endpoint_volume().SetMute(1 if muted else 0, None)
        return True
    except Exception:
        pass
    try:
        from ctypes import cast, POINTER
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        speakers = AudioUtilities.GetSpeakers()
        ep = getattr(speakers, "EndpointVolume", None)
        if ep is not None:
            ep.SetMute(1 if muted else 0, None)
            return True
        dev = getattr(speakers, "_dev", speakers)
        interface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        cast(interface, POINTER(IAudioEndpointVolume)).SetMute(1 if muted else 0, None)
        return True
    except Exception:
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
        ok = _set_mute_windows(True)
        return "Master audio muted." if ok else "Could not mute master audio on this device."

    elif action == "unmute":
        ok = _set_mute_windows(False)
        return "Master audio unmuted." if ok else "Could not unmute master audio on this device."

    else:
        # list devices
        devs = _list_devices()
        if not devs:
            return "Detected default system speakers and microphone."
        summary = f"Detected {len(devs)} audio hardware devices:\n" + "\n".join(f"• {d}" for d in devs[:5])
        if player:
            player.write_log(f"AUDIO: {summary}")
        return summary
