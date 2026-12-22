"""
actions/whatsapp_call.py — WhatsApp Voice/Video Calling & AI Message Relay.

Lets the user say:
  - "Call Shezan on WhatsApp and tell him I am home and parents have arrived"
  - "Video call Mom on WhatsApp"
  - "End the WhatsApp call"

When a spoken message is requested, SHAVIS opens WhatsApp Desktop, dials the
contact, pre-synthesizes natural SHAVIS voice audio while the phone rings, waits
until the call connects, speaks the message cleanly, optionally listens for the
recipient's reply, hangs up cleanly (if auto_hangup=True), and reports back to
the user.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

from core import outcome

_CALL_LOCK = threading.Lock()
_CALL_STATE = {
    "active": False,
    "contact": "",
    "phase": "idle",
    "spoken": "",
    "reply": "",
    "video": False,
}
_CANCEL_EVENT = threading.Event()


def _set_call_state(**kw) -> None:
    with _CALL_LOCK:
        _CALL_STATE.update(kw)


def _get_owner_name() -> str:
    try:
        from memory.memory_manager import load_memory
        mem = load_memory()
        nm = (mem.get("identity") or {}).get("name") or {}
        val = nm.get("value") if isinstance(nm, dict) else nm
        return str(val or "").strip()
    except Exception:
        return ""


def _set_mic_hold(player, held: bool) -> None:
    if player is None:
        return
    try:
        cb = getattr(player, "on_call_hold", None)
        if callable(cb):
            cb(bool(held))
    except Exception:
        pass


def _log(player, text: str) -> None:
    print(f"[WhatsAppCall] {text}")
    if player is not None:
        try:
            player.write_log(text)
        except Exception:
            pass


def _say(player, instruction: str) -> None:
    if player is not None and hasattr(player, "request_say"):
        try:
            player.request_say(instruction)
        except Exception:
            pass


def _call_worker(
    player,
    receiver: str,
    message: str,
    video: bool,
    wait_for_reply: bool,
    auto_hangup: bool,
    interactive_reply: bool,
) -> None:
    from core import whatsapp_audio as wa_audio
    from memory.config_manager import get_whatsapp_call_config
    from plugins import _whatsapp_core as wa

    _CANCEL_EVENT.clear()
    _set_call_state(active=True, contact=receiver, phase="initializing", spoken="", reply="", video=video)

    cfg = get_whatsapp_call_config()
    transport, why = wa.get()
    if transport is None:
        _set_call_state(active=False, phase="failed")
        _log(player, f"CALL: WhatsApp driver unavailable — {why}")
        _say(player, f"Tell the user clearly that the WhatsApp call to {receiver} could not start: {why}")
        return

    # Pre-synthesize spoken message in parallel while WhatsApp opens & dials
    tts_box: dict = {"spoken_text": "", "pcm": None, "sr": 24000, "done": threading.Event()}

    def _prepare_tts():
        try:
            owner = _get_owner_name()
            spoken_text = wa_audio.compose_call_message(receiver, message, owner_name=owner)
            pcm, sr = wa_audio.synthesize_call_pcm(spoken_text)
            tts_box["spoken_text"] = spoken_text
            tts_box["pcm"] = pcm
            tts_box["sr"] = sr
        except Exception as e:
            print(f"[WhatsAppCall] TTS prep error: {e}")
        finally:
            tts_box["done"].set()

    if message:
        threading.Thread(target=_prepare_tts, daemon=True, name="wa-call-tts").start()

    _set_call_state(phase="dialing")
    _log(player, f"CALL: Opening WhatsApp Desktop to {'video ' if video else ''}call '{receiver}'...")
    started, err = transport.start_call(receiver, video=video)
    if not started:
        _set_call_state(active=False, phase="failed")
        _log(player, f"CALL: Failed to dial {receiver} — {err}")
        _say(player, f"Tell the user briefly that the WhatsApp call to {receiver} could not be placed: {err}")
        return

    if _CANCEL_EVENT.is_set():
        transport.end_call()
        _set_call_state(active=False, phase="cancelled")
        return

    # Direct user call (no message to deliver on their behalf)
    if not message:
        _set_call_state(active=True, phase="ringing")
        _log(player, f"CALL: WhatsApp {'video ' if video else 'voice '}call to {receiver} is dialing.")
        _say(player, f"Tell the user in one short sentence that you started the WhatsApp call to {receiver} and handed the line over.")
        return

    # AI message delivery mode: wait up to 45s for recipient to answer
    _set_call_state(phase="ringing")
    _log(player, f"CALL: Ringing {receiver} — waiting for answer before speaking...")
    answered = False
    ring_deadline = time.monotonic() + 45.0
    while time.monotonic() < ring_deadline:
        if _CANCEL_EVENT.is_set():
            transport.end_call()
            _set_call_state(active=False, phase="cancelled")
            return
        st = transport.get_call_state()
        state = st.get("state", "idle")
        if state == "connected":
            answered = True
            break
        if state == "ended":
            _set_call_state(active=False, phase="unanswered")
            _log(player, f"CALL: {receiver} did not answer or declined the call.")
            _say(player, f"Tell the user briefly that {receiver} did not answer or declined the WhatsApp call.")
            return
        time.sleep(1.0)

    if not answered:
        # Cleanly cancel unanswered ring
        transport.end_call()
        _set_call_state(active=False, phase="timeout")
        _log(player, f"CALL: No answer from {receiver} after 45s — call ended.")
        _say(player, f"Tell the user briefly that {receiver} did not pick up the WhatsApp call after 45 seconds.")
        return

    # Connected! Wait for pre-synthesized PCM & speak cleanly without triggering SHAVIS's own mic
    _set_call_state(phase="speaking")
    tts_box["done"].wait(timeout=18.0)
    spoken_text = tts_box.get("spoken_text") or message
    pcm = tts_box.get("pcm")
    sr = tts_box.get("sr", 24000)
    _set_call_state(spoken=spoken_text)

    if pcm is None or getattr(pcm, "size", 0) == 0:
        _set_mic_hold(player, False)
        _set_call_state(active=False, phase="tts_failed")
        _log(player, f"CALL: Connected to {receiver}, but voice audio synthesis failed.")
        _say(player, f"Tell the user the WhatsApp call to {receiver} connected, but audio synthesis failed so they can speak directly.")
        return

    time.sleep(0.8)  # allow call audio channel to settle
    _set_mic_hold(player, True)
    caller_reply = ""
    try:
        _log(player, f"CALL: Connected to {receiver} — delivering message: \"{spoken_text}\"")
        wa_audio.play_call_pcm(pcm, sr, device_name=cfg.get("output_device", ""))

        if wait_for_reply and not _CANCEL_EVENT.is_set():
            _set_call_state(phase="listening_reply")
            _log(player, f"CALL: Listening for {receiver}'s response...")
            caller_reply = wa_audio.listen_caller_reply(
                max_wait_sec=13.0,
                silence_stop_sec=1.6,
                device_name=cfg.get("input_device", ""),
            )
            _set_call_state(reply=caller_reply)

            if caller_reply and interactive_reply and not _CANCEL_EVENT.is_set():
                ack_text = wa_audio.compose_call_message(
                    receiver,
                    f"Say a very brief polite closing thank-you confirming you'll pass along their response ({caller_reply[:120]}) and goodbye.",
                    owner_name=_get_owner_name(),
                )
                ack_pcm, ack_sr = wa_audio.synthesize_call_pcm(ack_text)
                if ack_pcm is not None and ack_pcm.size > 0:
                    wa_audio.play_call_pcm(ack_pcm, ack_sr, device_name=cfg.get("output_device", ""))
    finally:
        _set_mic_hold(player, False)

    if auto_hangup and not _CANCEL_EVENT.is_set():
        time.sleep(0.4)
        transport.end_call()
        _log(player, f"CALL: Message delivered to {receiver} — hung up cleanly.")

    _set_call_state(active=False, phase="completed")

    # Show report in HUD panel + report back to user by voice
    summary_lines = [
        f"Contact : {receiver}",
        f"Mode    : {'Video Call' if video else 'Voice Call'}",
        f"Delivered: {spoken_text}",
        f"Reply   : {caller_reply or '(No spoken reply captured)'}",
        f"Status  : {'Ended cleanly after delivery' if auto_hangup else 'Left call connected'}",
    ]
    if player is not None and hasattr(player, "show_content"):
        try:
            player.show_content(f"WHATSAPP CALL — {receiver.upper()}", "\n".join(summary_lines))
        except Exception:
            pass

    if caller_reply:
        _say(
            player,
            f"Tell the user concisely in their language that you called {receiver} on WhatsApp, "
            f"delivered the message ('{spoken_text}'), and {receiver} replied: '{caller_reply}'."
        )
    else:
        _say(
            player,
            f"Tell the user concisely in their language that you called {receiver} on WhatsApp "
            f"and delivered the message ('{spoken_text}')"
            + (" and hung up." if auto_hangup else " — the call is still active if they want to talk.")
        )


def whatsapp_call(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    from core import whatsapp_audio as wa_audio
    from memory.config_manager import get_whatsapp_call_config
    from plugins import _whatsapp_core as wa

    params = parameters or {}
    action = str(params.get("action") or "call").strip().lower()
    receiver = str(
        params.get("receiver") or params.get("contact") or params.get("name") or params.get("phone") or ""
    ).strip()
    message = str(params.get("message") or params.get("say") or params.get("tell") or "").strip()
    video = bool(params.get("video", False))

    if action in ("status", "state", "check"):
        transport, _ = wa.get()
        live_st = transport.get_call_state() if transport else {"state": "unknown"}
        with _CALL_LOCK:
            mem_st = dict(_CALL_STATE)
        return (
            f"Call worker phase={mem_st['phase']} contact={mem_st['contact'] or live_st.get('contact') or 'none'} "
            f"| WhatsApp UI state={live_st.get('state')} timer={live_st.get('timer') or '--'} "
            f"({live_st.get('detail', '')})"
        )

    if action in ("end", "hangup", "hang_up", "stop", "cancel"):
        _CANCEL_EVENT.set()
        _set_mic_hold(player, False)
        transport, why = wa.get()
        if transport is None:
            return outcome.failed("whatsapp_call", why)
        ended = transport.end_call()
        _set_call_state(active=False, phase="ended")
        if ended:
            _log(player, "CALL: Ended active WhatsApp call.")
            return outcome.done("whatsapp_call", action="end_call", ended=True)
        return outcome.unverified("whatsapp_call", "clicked/checked for End Call but no active call button was found")

    if action in ("setup_audio", "audio_setup", "devices"):
        devs = wa_audio.list_call_audio_devices()
        cfg = get_whatsapp_call_config()
        lines = [
            "WHATSAPP CALL AUDIO ROUTING",
            f"Current Output Device : {cfg.get('output_device') or devs.get('default_out') or 'System default'}",
            f"Current Input Listener: {cfg.get('input_device') or devs.get('default_in') or 'System default'}",
            f"Virtual Audio Outputs : {', '.join(devs['virtual_outputs'][:6]) or 'None detected (using speakers)'}",
            f"Virtual Audio Inputs  : {', '.join(devs['virtual_inputs'][:6]) or 'None detected (using microphone)'}",
            "",
            "Tip: If Voicemeeter or VB-Cable is installed, choose its Virtual Input as Call Voice Output in",
            "Controls -> Audio & Mic Calibration and route that bus to WhatsApp Microphone for silent crystal-clear AI calls.",
        ]
        txt = "\n".join(lines)
        if player is not None and hasattr(player, "show_content"):
            player.show_content("WHATSAPP CALL AUDIO", txt)
        return txt

    # Default: place call
    if not receiver:
        return outcome.failed("whatsapp_call", "no contact name or phone number was provided")

    cfg = get_whatsapp_call_config()
    if cfg.get("confirm_before_call"):
        try:
            from core.confirm import ask_confirmation
            ok = ask_confirmation(
                f"WhatsApp {'Video ' if video else 'Voice '}Call -> {receiver}",
                f"Speak on answer: {message}" if message else "Direct WhatsApp call (hand over to you)",
                timeout=30.0,
            )
            if not ok:
                return outcome.cancelled("whatsapp_call", to=receiver)
        except Exception:
            pass

    wait_reply = bool(params.get("wait_for_reply", cfg["wait_for_reply"] if message else False))
    auto_hangup = bool(params.get("auto_hangup", cfg["auto_hangup"] if message else False))
    interactive = bool(params.get("interactive_reply", cfg["interactive_reply"]))

    threading.Thread(
        target=_call_worker,
        args=(player, receiver, message, video, wait_reply, auto_hangup, interactive),
        daemon=True,
        name="whatsapp-call-worker",
    ).start()

    return outcome.started(
        "whatsapp_call",
        to=receiver,
        video=video,
        has_message=bool(message),
    )


TOOL = {
    "name": "whatsapp_call",
    "description": (
        "Places a real WhatsApp Desktop voice or video call to a contact or phone number, "
        "and can deliver a spoken message once they answer, listen for their reply, hang up, "
        "and report back what they said. "
        "Use when user says 'call Shezan on WhatsApp', 'call Mom and tell her I am home', "
        "'video call ...', 'hang up WhatsApp call', or 'check call status'. "
        "Pass ONLY what the user wants communicated in 'message' (in the user's language). "
        "Leave 'message' empty if the user just wants you to dial so they can talk."
    ),
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "call | end | status | setup_audio (default: call)",
            },
            "receiver": {
                "type": "STRING",
                "description": "Contact name or phone number on WhatsApp (e.g. 'Shezan', '+9198...')",
            },
            "message": {
                "type": "STRING",
                "description": "Optional spoken message for SHAVIS to say once the contact picks up",
            },
            "video": {
                "type": "BOOLEAN",
                "description": "True for video call, False (default) for voice call",
            },
            "wait_for_reply": {
                "type": "BOOLEAN",
                "description": "Listen briefly after delivering message to capture what they reply (default: true when message is set)",
            },
            "auto_hangup": {
                "type": "BOOLEAN",
                "description": "Hang up automatically after delivering message (default: true when message is set, false otherwise)",
            },
        },
        "required": [],
    },
    "handler": whatsapp_call,
}
