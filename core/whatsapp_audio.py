"""
core/whatsapp_audio.py — Speech Synthesis, Virtual Audio Cable / Voicemeeter Routing,
and Caller Reply Capture for SHAVIS WhatsApp Voice Calls.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import tempfile
import wave
from typing import Optional

import numpy as np


_VIRTUAL_KEYWORDS = (
    "cable input",
    "cable output",
    "vb-audio",
    "voicemeeter input",
    "voicemeeter aux input",
    "voicemeeter vaio",
    "voicemeeter out",
    "virtual",
    "blackhole",
    "loopback",
)


def list_call_audio_devices() -> dict:
    """Inspect system & virtual audio devices for WhatsApp call audio routing."""
    info = {
        "default_out": "",
        "default_in": "",
        "outputs": [],
        "inputs": [],
        "virtual_outputs": [],
        "virtual_inputs": [],
    }
    try:
        import sounddevice as sd
        from core.audio_devices import list_devices
        info["outputs"] = list_devices("output")
        info["inputs"] = list_devices("input")

        try:
            d_in, d_out = sd.default.device
            if d_out is not None and d_out >= 0:
                info["default_out"] = sd.query_devices(d_out).get("name", "")
            if d_in is not None and d_in >= 0:
                info["default_in"] = sd.query_devices(d_in).get("name", "")
        except Exception:
            pass

        seen_vo, seen_vi = set(), set()
        for dev in sd.query_devices():
            nm = (dev.get("name") or "").strip()
            low = nm.lower()
            if not any(k in low for k in _VIRTUAL_KEYWORDS):
                continue
            if dev.get("max_output_channels", 0) > 0 and nm not in seen_vo:
                seen_vo.add(nm)
                info["virtual_outputs"].append(nm)
            if dev.get("max_input_channels", 0) > 0 and nm not in seen_vi:
                seen_vi.add(nm)
                info["virtual_inputs"].append(nm)
    except Exception:
        pass
    return info


def compose_call_message(receiver: str, raw_instruction: str, owner_name: str = "") -> str:
    """Turn a user request like 'tell him I am home and parents have arrived' into natural spoken dialogue."""
    raw = " ".join((raw_instruction or "").split()).strip()
    if not raw:
        return ""
    try:
        from core import gemini
        who = owner_name.strip() or "the user"
        prompt = (
            f"You are SHAVIS, an AI assistant placing a live WhatsApp phone call to '{receiver}' "
            f"on behalf of {who}.\n"
            f"What {who} told you to convey: {raw!r}\n\n"
            "Write the EXACT short, warm, natural 1-2 sentence spoken greeting & message to say as soon as "
            f"{receiver} picks up the phone. Use third person for {who} ('{who} wanted me to let you know...'), "
            "sound human and clear, match the language of the request (English or Hindi/Hinglish), and output ONLY "
            "the spoken words—no quotes, no stage directions, no markdown."
        )
        out = gemini.text(prompt, tier=gemini.FAST, timeout_ms=10_000)
        out = (out or "").strip().strip('"').strip("'")
        if out and len(out) >= 12:
            return out
    except Exception:
        pass

    sender_phrase = f" on behalf of {owner_name}" if owner_name else ""
    return f"Hello {receiver}, this is SHAVIS calling{sender_phrase}. Quick message for you: {raw}."


def synthesize_call_pcm(text: str, voice_name: str = "") -> tuple[np.ndarray, int]:
    """
    Synthesize natural speech PCM (`float32`, mono, sample_rate).
    Primary: Gemini Live Native Audio (SHAVIS's authentic 24 kHz voice).
    Fallback: Windows SAPI SpFileStream WAV (offline instant).
    """
    clean_text = " ".join((text or "").split()).strip()
    if not clean_text:
        return np.zeros(0, dtype=np.float32), 24000

    # 1. Primary: Gemini Live native audio in SHAVIS's configured voice
    try:
        from core.paths import api_keys_file
        from memory.config_manager import get_voice
        from google import genai
        from google.genai import types

        cfg_data = json.loads(api_keys_file().read_text(encoding="utf-8"))
        key = str(cfg_data.get("gemini_api_key") or "").strip()
        if key and not cfg_data.get("local_only"):
            voice = (voice_name or get_voice() or "Charon").strip()
            client = genai.Client(api_key=key)

            async def _synth() -> bytes:
                cfg = types.LiveConnectConfig(
                    response_modalities=["AUDIO"],
                    system_instruction=(
                        "You are speaking live on a phone call. Read ONLY the exact message requested, "
                        "clearly and warmly, with zero extra commentary."
                    ),
                    speech_config=types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                        )
                    ),
                )
                chunks: list[bytes] = []
                async with client.aio.live.connect(model="models/gemini-3.1-flash-live-preview", config=cfg) as sess:
                    await sess.send_client_content(
                        turns={"role": "user", "parts": [{"text": f"Say aloud cleanly: {clean_text}"}]},
                        turn_complete=True,
                    )
                    async for resp in sess.receive():
                        if resp.data:
                            chunks.append(resp.data)
                        if resp.server_content and resp.server_content.turn_complete:
                            break
                return b"".join(chunks)

            pcm_bytes = asyncio.run(asyncio.wait_for(_synth(), timeout=18.0))
            if pcm_bytes and len(pcm_bytes) > 1000:
                arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
                return arr, 24000
    except Exception as e:
        print(f"[WhatsAppAudio] Gemini Live TTS fallback ({e})")

    # 2. Fallback: Offline Windows SAPI WAV
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        fd, wp = tempfile.mkstemp(prefix="shavis_call_", suffix=".wav")
        os.close(fd)
        try:
            sp = win32com.client.Dispatch("SAPI.SpVoice")
            fs = win32com.client.Dispatch("SAPI.SpFileStream")
            fs.Open(wp, 3)
            sp.AudioOutputStream = fs
            sp.Speak(clean_text)
            fs.Close()
            with wave.open(wp, "rb") as wf:
                sr = wf.getframerate()
                ch = wf.getnchannels()
                raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
                if ch > 1:
                    raw = raw.reshape(-1, ch).mean(axis=1)
                return raw, sr
        finally:
            try:
                os.remove(wp)
            except Exception:
                pass
    except Exception as e:
        print(f"[WhatsAppAudio] SAPI TTS failed: {e}")

    return np.zeros(0, dtype=np.float32), 24000


def play_call_pcm(pcm: np.ndarray, samplerate: int, device_name: str = "") -> None:
    """Play speech PCM onto configured Call Output (virtual cable or default speakers)."""
    if pcm is None or pcm.size == 0:
        return
    import sounddevice as sd
    from core.audio_devices import resolve

    target_name = device_name
    if not target_name:
        try:
            from memory.config_manager import get_output_device
            target_name = get_output_device()
        except Exception:
            target_name = ""

    dev_idx = resolve(target_name, "output") if target_name else None
    try:
        sd.play(pcm, samplerate=samplerate, device=dev_idx)
        sd.wait()
    except Exception as e:
        if dev_idx is not None:
            print(f"[WhatsAppAudio] Call output '{target_name}' failed ({e}) — trying system default")
            sd.play(pcm, samplerate=samplerate, device=None)
            sd.wait()
        else:
            raise


def listen_caller_reply(
    max_wait_sec: float = 13.0,
    silence_stop_sec: float = 1.6,
    device_name: str = "",
) -> str:
    """Record caller speech via VAD and transcribe with Gemini, returning clean transcript or ''."""
    try:
        import sounddevice as sd
        from core.audio_devices import resolve
        from memory.config_manager import get_input_device
    except Exception:
        return ""

    target_in = device_name or get_input_device()
    dev_idx = resolve(target_in, "input") if target_in else None
    sr = 16000
    chunk = 1600  # 100ms
    frames: list[np.ndarray] = []
    speech_started = False
    silence_sec = 0.0
    start_t = None

    try:
        with sd.InputStream(samplerate=sr, channels=1, dtype="int16", blocksize=chunk, device=dev_idx) as st:
            import time as _t
            start_t = _t.monotonic()
            while (_t.monotonic() - start_t) < max_wait_sec:
                indata, _ = st.read(chunk)
                x = indata[:, 0] if indata.ndim > 1 else indata.ravel()
                rms = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
                if rms > 260.0:
                    speech_started = True
                    silence_sec = 0.0
                    frames.append(x.copy())
                elif speech_started:
                    frames.append(x.copy())
                    silence_sec += chunk / sr
                    if silence_sec >= silence_stop_sec and len(frames) >= 6:
                        break
                elif (_t.monotonic() - start_t) >= 7.0:
                    # Caller remained silent for 7s
                    break
    except Exception as e:
        print(f"[WhatsAppAudio] Reply capture error: {e}")
        return ""

    if not speech_started or len(frames) < 4:
        return ""

    audio_i16 = np.concatenate(frames)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(audio_i16.tobytes())

    try:
        from core import gemini
        text = gemini.vision(
            "Transcribe ONLY the exact words spoken by the person in this phone call clip. "
            "Preserve English/Hindi naturally. Output nothing if unintelligible or silence.",
            buf.getvalue(),
            mime="audio/wav",
            tier=gemini.FAST,
            timeout_ms=12_000,
        )
        return (text or "").strip()
    except Exception:
        return ""
