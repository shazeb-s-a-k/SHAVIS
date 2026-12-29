import json
import sys
from pathlib import Path

from core.paths import api_keys_file, config_dir, data_dir, ensure_migrated

def get_base_dir() -> Path:
    return data_dir()

ensure_migrated()
BASE_DIR    = get_base_dir()
CONFIG_DIR  = config_dir()
CONFIG_FILE = api_keys_file()

def ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

def config_exists() -> bool:
    return CONFIG_FILE.exists()

def save_api_keys(gemini_api_key: str) -> None:
    ensure_config_dir()

    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    data["gemini_api_key"] = gemini_api_key.strip()

    CONFIG_FILE.write_text(
        json.dumps(data, indent=2),
        encoding="utf-8"
    )

def load_api_keys() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"❌ Failed to load api_keys.json: {e}")
        return {}

def get_gemini_key() -> str | None:
    return load_api_keys().get("gemini_api_key")

def is_configured() -> bool:
    key = get_gemini_key()
    return bool(key and len(key) > 15)


def get_assistant_name() -> str:
    """Return the configured assistant name, or 'SHAVIS' if not set."""
    return load_api_keys().get("assistant_name", "SHAVIS") or "SHAVIS"


def get_user_name() -> str:
    """Return the configured user name for addressing."""
    return load_api_keys().get("user_name", "")


def save_assistant_config(assistant_name: str, user_name: str) -> None:
    """Persist assistant name and user name to config."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["assistant_name"] = assistant_name.strip() or "SHAVIS"
    data["user_name"] = user_name.strip()
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


# ── Assistant voice ──────────────────────────────────────────────────────────
# Gemini Live prebuilt voices. Names are proper nouns — identical in every
# language, so this list is safe to show verbatim in any locale.
AVAILABLE_VOICES = ["Charon", "Puck", "Kore", "Fenrir", "Aoede"]
DEFAULT_VOICE    = "Charon"


def get_voice() -> str:
    """Return the configured Live voice, falling back to the default if unset
    or if the stored value is not a voice we recognise."""
    v = load_api_keys().get("voice_name", DEFAULT_VOICE) or DEFAULT_VOICE
    return v if v in AVAILABLE_VOICES else DEFAULT_VOICE


def save_voice(voice_name: str) -> None:
    """Persist the chosen Live voice. Unknown names collapse to the default so a
    bad value can never reach the API and break the session."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    v = (voice_name or "").strip()
    data["voice_name"] = v if v in AVAILABLE_VOICES else DEFAULT_VOICE
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


DEFAULT_WAKE_THRESHOLD = 0.35
WAKE_MODEL_CHOICES = ("auto", "hey_shavis", "hey_shavis_v8", "hey_shavis_v3", "hey_shavis_v2", "custom")


def _normalize_wake_config(
    raw: dict | None,
    enabled_fallback: bool = False,
    never_sleep_fallback: bool = False,
) -> dict:
    cfg = {
        "enabled": bool(enabled_fallback),
        "threshold": DEFAULT_WAKE_THRESHOLD,
        "model": "auto",
        "custom_model_path": "",
        "wake_agc": True,
        "cooldown_sec": 2.0,
        "never_sleep": bool(never_sleep_fallback),
    }
    if isinstance(raw, dict):
        if "enabled" in raw:
            cfg["enabled"] = bool(raw["enabled"])
        if "threshold" in raw:
            try:
                cfg["threshold"] = round(max(0.10, min(0.90, float(raw["threshold"]))), 2)
            except (TypeError, ValueError):
                pass
        if "model" in raw:
            m = str(raw["model"] or "auto").strip().lower()
            if m in ("hey_jarvis", "jarvis"):
                m = "auto"
            cfg["model"] = m if m in WAKE_MODEL_CHOICES else "auto"
        if "custom_model_path" in raw:
            cfg["custom_model_path"] = str(raw["custom_model_path"] or "").strip()
        if "wake_agc" in raw:
            cfg["wake_agc"] = bool(raw["wake_agc"])
        if "cooldown_sec" in raw:
            try:
                cfg["cooldown_sec"] = round(max(0.5, min(10.0, float(raw["cooldown_sec"]))), 1)
            except (TypeError, ValueError):
                pass
        if "never_sleep" in raw:
            cfg["never_sleep"] = bool(raw["never_sleep"])
    return cfg


def get_wake_config() -> dict:
    """Return normalized wake-word settings from api_keys.json."""
    data = load_api_keys()
    ns_fallback = float(data.get("sleep_timeout", 120.0)) <= 0.0
    return _normalize_wake_config(
        data.get("wake_config"),
        bool(data.get("wake_word_enabled", False)),
        never_sleep_fallback=ns_fallback,
    )


def get_never_sleep_enabled() -> bool:
    """True when the assistant should never auto-sleep (stays awake continuously)."""
    data = load_api_keys()
    wc = data.get("wake_config") if isinstance(data.get("wake_config"), dict) else {}
    if "never_sleep" in wc:
        return bool(wc.get("never_sleep"))
    return float(data.get("sleep_timeout", 120.0)) <= 0.0


def save_wake_config(**fields) -> dict:
    """Persist one or more wake-word settings cleanly."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    cur_timeout = float(data.get("sleep_timeout", 120.0))
    cur = _normalize_wake_config(
        data.get("wake_config"),
        bool(data.get("wake_word_enabled", False)),
        never_sleep_fallback=(cur_timeout <= 0.0),
    )
    cur.update(fields)
    norm = _normalize_wake_config(cur, cur.get("enabled", False), cur.get("never_sleep", False))
    if "never_sleep" in fields:
        if norm["never_sleep"]:
            if cur_timeout > 0.0:
                data["prev_sleep_timeout"] = cur_timeout
            data["sleep_timeout"] = 0.0
        elif cur_timeout <= 0.0:
            data["sleep_timeout"] = float(data.get("prev_sleep_timeout", 120.0) or 120.0)
    data["wake_config"] = norm
    data["wake_word_enabled"] = bool(norm["enabled"])
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
    return norm


def get_wake_word_enabled() -> bool:
    """Whether local wake-word gating is on (assistant sleeps until wake phrase)."""
    return bool(load_api_keys().get("wake_word_enabled", False))


def save_wake_word_enabled(enabled: bool) -> None:
    save_wake_config(enabled=bool(enabled))


def get_push_to_talk_enabled() -> bool:
    """Hold-a-key-to-speak. When on, the mic is closed unless the chord is held."""
    return load_api_keys().get("push_to_talk_enabled", False)


def save_push_to_talk_enabled(enabled: bool) -> None:
    _save_flag("push_to_talk_enabled", enabled)


PILOT_MODES = ("drive", "guide", "background")
PILOT_SPEEDS = ("slow", "normal", "fast")


def _normalize_pilot_config(raw: dict | None) -> dict:
    cfg = {
        "mode": "drive",
        "mouse_speed": "normal",
        "overlay_enabled": True,
        "pause_on_user_input": True,
        "double_esc_stop": True,
        "safety_confirmations": True,
        "password_shield": True,
        "verify_steps": True,
        "custom_instructions": "",
        "private_apps": [],
    }
    if not isinstance(raw, dict):
        return cfg
    m = str(raw.get("mode") or "drive").strip().lower()
    cfg["mode"] = m if m in PILOT_MODES else "drive"
    sp = str(raw.get("mouse_speed") or "normal").strip().lower()
    cfg["mouse_speed"] = sp if sp in PILOT_SPEEDS else "normal"
    for bkey in (
        "overlay_enabled",
        "pause_on_user_input",
        "double_esc_stop",
        "safety_confirmations",
        "password_shield",
        "verify_steps",
    ):
        if bkey in raw:
            cfg[bkey] = bool(raw[bkey])
    if "custom_instructions" in raw:
        cfg["custom_instructions"] = str(raw.get("custom_instructions") or "").strip()[:1200]
    if "private_apps" in raw:
        apps_raw = raw.get("private_apps")
        if isinstance(apps_raw, str):
            apps_raw = [x.strip() for x in apps_raw.split(",")]
        if isinstance(apps_raw, list):
            cleaned = []
            seen = set()
            for item in apps_raw:
                s = str(item or "").strip()
                if s and s.lower() not in seen:
                    seen.add(s.lower())
                    cleaned.append(s[:80])
            cfg["private_apps"] = cleaned[:30]
    return cfg


def get_pilot_config() -> dict:
    """Return normalized SI Desktop Pilot & Privacy Shield settings."""
    data = load_api_keys()
    return _normalize_pilot_config(data.get("pilot_config"))


def save_pilot_config(**fields) -> dict:
    """Persist one or more SI Desktop Pilot settings cleanly into api_keys.json."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    cur = _normalize_pilot_config(data.get("pilot_config"))
    cur.update(fields)
    norm = _normalize_pilot_config(cur)
    data["pilot_config"] = norm
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
    return norm


def is_app_shielded(app_name: str = "", window_title: str = "") -> bool:
    """True when the given process/title matches a user-protected Private App."""
    priv = get_pilot_config().get("private_apps") or []
    if not priv:
        return False
    hay = f"{app_name or ''} {window_title or ''}".lower()
    return any(p.lower() in hay for p in priv if p)


HUD_STYLES = ("face", "deck", "core")


def get_hud_style() -> str:
    """Which centrepiece the HUD draws: the animated head, or the reactor core.

    Taste, not capability — both render in the same software painter and cost
    about the same. Defaults to the head because that is what SHAVIS shipped
    with; anyone who preferred the older look can switch back in ⚙ and the
    choice survives a restart.
    """
    v = str(load_api_keys().get("hud_style", "face")).strip().lower()
    return v if v in HUD_STYLES else "face"


def save_hud_style(style: str) -> None:
    s = str(style or "").strip().lower()
    _save_flag("hud_style", s if s in HUD_STYLES else "face")


# ── Live-session tuning ──────────────────────────────────────────────────────
# Everything here is optional and has a working default, so an untouched
# config behaves exactly like a configured one. Each value is also a way out:
# if a future model dislikes one of these, set it back and nothing else changes.

def get_thinking_enabled() -> bool:
    """Whether the Live model may spend tokens thinking before it answers.

    Off by default. A voice assistant is judged on how fast it starts talking,
    and the reasoning that actually needs deliberation in this app is delegated
    to the planning tools, which run on a separate non-Live model.
    """
    return bool(load_api_keys().get("thinking_enabled", False))


def save_thinking_enabled(enabled: bool) -> None:
    _save_flag("thinking_enabled", enabled)


def get_turn_tuning() -> dict:
    """How eagerly the server decides you have stopped speaking.

    OFF by default, and that default was earned. Cutting turns shorter looks
    like a free speed win and is not: proactive audio has to judge whether an
    utterance was even addressed to the assistant, and a turn clipped early
    gives it less to judge, so it stays quiet — and the reply to your first
    sentence only arrives once your second one has given it enough context.
    That reads as the assistant being a turn behind, which is far worse than
    the fraction of a second the tuning saves.

    Turn it on with "turn_tuning": {"enabled": true} if your own microphone and
    speaking pace suit it. `silence_ms` is the one that is felt: the pause the
    server sits through before accepting your turn is over.
    """
    cfg = load_api_keys().get("turn_tuning")
    cfg = cfg if isinstance(cfg, dict) else {}

    def _int(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(cfg.get(key, default))))
        except (TypeError, ValueError):
            return default

    return {
        "enabled":    bool(cfg.get("enabled", False)),
        "silence_ms": _int("silence_ms", 550, 200, 3000),
        "prefix_ms":  _int("prefix_ms", 150, 0, 1000),
        # "high" = quicker to decide speech has ended.
        "end_sensitivity":   str(cfg.get("end_sensitivity", "high")).lower(),
        "start_sensitivity": str(cfg.get("start_sensitivity", "default")).lower(),
    }


def save_turn_tuning(values: dict) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    cur = data.get("turn_tuning")
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    data["turn_tuning"] = cur
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_proactive_audio_enabled() -> bool:
    """Whether the model gets to decide an utterance was not aimed at it and
    stay quiet.

    On by default — it is what stops the assistant answering the room. But it
    is also the first thing to switch off if replies ever seem to arrive a turn
    late: what looks like lag is usually the model having judged your previous
    sentence as not addressed to it, and only changing its mind once the next
    one arrives.
    """
    return bool(load_api_keys().get("proactive_audio", True))


def save_proactive_audio_enabled(enabled: bool) -> None:
    _save_flag("proactive_audio", enabled)


MEDIA_RESOLUTIONS = ("default", "low", "medium", "high")


def get_media_resolution() -> str:
    """How finely the model tokenises the screenshots and camera frames it is
    sent. 'medium' keeps on-screen text readable at a fraction of the tokens a
    full-resolution frame costs; 'low' is cheaper still but starts losing small
    text, which is most of what screen captures are for."""
    v = str(load_api_keys().get("media_resolution", "medium")).strip().lower()
    return v if v in MEDIA_RESOLUTIONS else "medium"


def save_media_resolution(value: str) -> None:
    v = str(value or "").strip().lower()
    _save_flag("media_resolution", v if v in MEDIA_RESOLUTIONS else "medium")


def _save_flag(key: str, value) -> None:
    """Read-modify-write one key without disturbing the rest of the config."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[key] = bool(value) if isinstance(value, bool) else value
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_brief_enabled() -> bool:
    return load_api_keys().get("morning_brief_enabled", True)


def save_brief_enabled(enabled: bool) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data["morning_brief_enabled"] = enabled
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


# ── Audio devices ────────────────────────────────────────────────────────────
# Stored as device NAMES, not sounddevice indices. Indices shift every time a
# USB device is plugged in or removed, so a saved index silently starts pointing
# at a different microphone. The empty string means "system default", which is
# both the factory setting and what an unresolvable saved device falls back to —
# so unplugging a headset degrades to the built-in speakers instead of crashing.

def update_config(**fields) -> None:
    """Set one or more top-level settings, leaving others intact."""
    _patch_config(**fields)

def _patch_config(**fields) -> None:
    """Read-modify-write one or more keys in api_keys.json.

    Every setter in this file open-coded this. Collapsing it here means a new
    setting is one line, and there is one place where a corrupt config file is
    handled instead of nine."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data.update(fields)
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def get_input_device() -> str:
    """Microphone device name, or '' for the system default."""
    return (load_api_keys().get("input_device", "") or "").strip()


def save_input_device(name: str) -> None:
    _patch_config(input_device=(name or "").strip())


def get_output_device() -> str:
    """Speaker device name, or '' for the system default."""
    return (load_api_keys().get("output_device", "") or "").strip()


def save_output_device(name: str) -> None:
    _patch_config(output_device=(name or "").strip())


DEFAULT_MIC_PROFILE: dict = {
    "gain": 1.0,
    "noise_gate": 0.0,
    "agc_enabled": False,
    "agc_target": 0.16,
    "hpf_enabled": True,
    "limiter_enabled": True,
}


def _normalize_mic_profile(raw: dict | None) -> dict:
    p = dict(DEFAULT_MIC_PROFILE)
    if isinstance(raw, dict):
        if "gain" in raw:
            try:
                p["gain"] = max(0.25, min(12.0, float(raw["gain"])))
            except (TypeError, ValueError):
                pass
        if "noise_gate" in raw:
            try:
                p["noise_gate"] = max(0.0, min(0.15, float(raw["noise_gate"])))
            except (TypeError, ValueError):
                pass
        if "agc_enabled" in raw:
            p["agc_enabled"] = bool(raw["agc_enabled"])
        if "agc_target" in raw:
            try:
                p["agc_target"] = max(0.05, min(0.40, float(raw["agc_target"])))
            except (TypeError, ValueError):
                pass
        if "hpf_enabled" in raw:
            p["hpf_enabled"] = bool(raw["hpf_enabled"])
        if "limiter_enabled" in raw:
            p["limiter_enabled"] = bool(raw["limiter_enabled"])
    return p


def get_mic_profile(device_name: str | None = None) -> dict:
    """Return stored DSP profile (boost, gate, AGC, HPF) for `device_name`,
    falling back to global `mic_dsp` or `DEFAULT_MIC_PROFILE`."""
    data = load_api_keys()
    dev = (get_input_device() if device_name is None else device_name).strip()
    key = dev or "__default__"
    profiles = data.get("mic_profiles")
    if isinstance(profiles, dict) and key in profiles and isinstance(profiles[key], dict):
        return _normalize_mic_profile(profiles[key])
    if device_name is None and isinstance(data.get("mic_dsp"), dict):
        return _normalize_mic_profile(data["mic_dsp"])
    return dict(DEFAULT_MIC_PROFILE)


def save_mic_profile(profile: dict, device_name: str | None = None) -> dict:
    """Persist calibrated DSP settings per-microphone AND as the active `mic_dsp`."""
    norm = _normalize_mic_profile(profile)
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    dev = (data.get("input_device", "") if device_name is None else device_name).strip()
    key = dev or "__default__"
    profiles = data.get("mic_profiles")
    if not isinstance(profiles, dict):
        profiles = {}
    profiles[key] = norm
    data["mic_profiles"] = profiles
    data["mic_dsp"] = norm
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
    return norm


def get_plugin_enabled(plugin_name: str) -> bool:
    """Plugins are enabled by default the moment they're discovered (opt-out model)."""
    return load_api_keys().get("plugins_enabled", {}).get(plugin_name, True)


# ── Per-plugin settings ("tokens" / connection details) ───────────────────────
# Generic store so a plugin can declare its own config fields (PLUGIN_SETTINGS)
# and the settings UI renders + persists them WITHOUT any core edit — keeping the
# drop-in model intact. Values live under plugin_config[<namespace>][<key>].
# A namespace defaults to the plugin name, but a suite of plugins (e.g. the
# several printer plugins) can share ONE namespace.
def get_plugin_config(namespace: str) -> dict:
    """All stored values for a namespace (empty dict if none set yet)."""
    cfg = load_api_keys().get("plugin_config")
    val = cfg.get(namespace) if isinstance(cfg, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_plugin_setting(namespace: str, key: str, default=None):
    """A single value from a namespace, or `default` if unset."""
    return get_plugin_config(namespace).get(key, default)


def save_plugin_config(namespace: str, values: dict) -> None:
    """Merge `values` into a namespace's stored config (read-modify-write, like
    every other helper here). Only the provided keys are touched."""
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    pc = data.get("plugin_config")
    if not isinstance(pc, dict):
        pc = {}
    cur = pc.get(namespace)
    if not isinstance(cur, dict):
        cur = {}
    cur.update(values)
    pc[namespace] = cur
    data["plugin_config"] = pc
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")


def save_plugin_enabled(plugin_name: str, enabled: bool) -> None:
    ensure_config_dir()
    data: dict = {}
    if CONFIG_FILE.exists():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    plugins_cfg = data.get("plugins_enabled")
    if not isinstance(plugins_cfg, dict):
        plugins_cfg = {}
    plugins_cfg[plugin_name] = enabled
    data["plugins_enabled"] = plugins_cfg
    CONFIG_FILE.write_text(json.dumps(data, indent=4), encoding="utf-8")
def get_sleep_timeout() -> float:
    return float(load_api_keys().get("sleep_timeout", 120.0))

def save_sleep_timeout(timeout: float) -> None:
    _patch_config(sleep_timeout=float(timeout))


# ── OTA Auto-Updater preferences ─────────────────────────────────────────────
def get_ota_enabled() -> bool:
    return bool(load_api_keys().get("ota_enabled", True))


def save_ota_enabled(enabled: bool) -> None:
    _patch_config(ota_enabled=bool(enabled))


def get_ota_skipped_version() -> str:
    return str(load_api_keys().get("ota_skipped_version") or "").strip()


def save_ota_skipped_version(version: str) -> None:
    _patch_config(ota_skipped_version=str(version or "").strip())

def get_ui_scale() -> float:
    try:
        return max(0.75, min(1.5, float(load_api_keys().get("ui_scale", 1.0))))
    except Exception:
        return 1.0


def save_ui_scale(scale: float) -> None:
    _patch_config(ui_scale=round(max(0.75, min(1.5, float(scale))), 2))


# ── Mark LVIII Providers, UI Look & Extended Settings ────────────────────────
PROVIDER_MODE_GEMINI = "gemini"      # the conversation runs on the Live API
PROVIDER_MODE_PIPELINE = "pipeline"  # STT -> LLM -> TTS, assembled from providers


def _upgrade_ids(block: dict) -> dict:
    """Give every catalog service its own id and its own stored settings.

    One provider serves Ollama, OpenAI, MiniMax and a dozen more, and they used
    to share ONE block of settings under "openai_compat" — so the fallback and
    ② THINKING could not be two different services, picking one overwrote the
    other's address, and an API key typed for MiniMax was sent to OpenAI after
    a switch. Each service is now "<provider>@<entry>", e.g.
    "openai_compat@minimax", with settings of its own.

    An older config is converted as it is read, not by a migration step: the
    shared block moves to the service its "catalog" key names (its key belonged
    to that service and nothing else), and every reference to it follows.
    Writing the providers block back persists it; until then nothing on disk
    changes."""
    creds = block.get("creds")
    if not isinstance(creds, dict):
        return block
    creds = dict(creds)
    moved: dict = {}
    for pid, cfg in list(creds.items()):
        if "@" in pid or not isinstance(cfg, dict):
            continue
        eid = str(cfg.get("catalog") or "").strip()
        if not eid:
            continue
        new = f"{pid}@{eid}"
        creds.setdefault(new, dict(cfg))
        del creds[pid]
        moved[pid] = new
    if not moved:
        return block
    block = dict(block)
    block["creds"] = creds
    pipe = block.get("pipeline")
    if isinstance(pipe, dict):
        block["pipeline"] = {k: moved.get(v, v) for k, v in pipe.items()}
    for key in ("sidecar", "coding"):
        if block.get(key) in moved:
            block[key] = moved[block[key]]
    return block


def get_providers() -> dict:
    """The whole providers block, or an empty dict."""
    val = load_api_keys().get("providers")
    return _upgrade_ids(dict(val)) if isinstance(val, dict) else {}


def get_provider_mode() -> str:
    """Which engine holds the conversation. Defaults to Gemini Live."""
    mode = str(get_providers().get("mode", "") or "").strip().lower()
    return mode if mode in (PROVIDER_MODE_GEMINI, PROVIDER_MODE_PIPELINE) \
        else PROVIDER_MODE_GEMINI


def get_provider_config(provider_id: str) -> dict:
    """Stored settings for one provider — address, model, key, limits."""
    creds = get_providers().get("creds")
    val = creds.get(provider_id) if isinstance(creds, dict) else None
    return dict(val) if isinstance(val, dict) else {}


def get_pipeline() -> dict:
    """Which provider fills each slot of the pipeline engine."""
    val = get_providers().get("pipeline")
    return dict(val) if isinstance(val, dict) else {}


def get_sidecar_provider() -> str:
    """The provider id used for one-shot calls when Gemini cannot answer them,
    or '' for none.

    Separate from the conversation on purpose: these are different jobs with
    different failure modes. Gemini's Live quota and its text quota are separate
    pools, and on the free tier it is the text pool that runs out first — which
    kills document reading, screen reasoning and code generation while the
    conversation carries on. Being able to point only those at another model,
    without changing the voice at all, is the cheapest useful thing this whole
    folder does.
    """
    return str(get_providers().get("sidecar", "") or "").strip()


def _patch_providers(**fields) -> None:
    p = get_providers()
    p.update(fields)
    _patch_config(providers=p)


def save_provider_mode(mode: str) -> None:
    mode = (mode or "").strip().lower()
    _patch_providers(mode=mode if mode in (PROVIDER_MODE_GEMINI,
                                           PROVIDER_MODE_PIPELINE)
                     else PROVIDER_MODE_GEMINI)


def save_provider_config(provider_id: str, values: dict) -> None:
    """Merge settings for one provider. Only the given keys are touched, so the
    panel can save one field without reading and rewriting the rest."""
    p = get_providers()
    creds = p.get("creds")
    if not isinstance(creds, dict):
        creds = {}
    cur = creds.get(provider_id)
    cur = dict(cur) if isinstance(cur, dict) else {}
    cur.update(values or {})
    creds[provider_id] = cur
    p["creds"] = creds
    _patch_config(providers=p)


def save_pipeline(stt: str = None, llm: str = None, tts: str = None) -> None:
    """Set one or more pipeline slots. `None` leaves a slot alone; '' clears it."""
    p = get_providers()
    pipe = p.get("pipeline")
    pipe = dict(pipe) if isinstance(pipe, dict) else {}
    for slot, value in (("stt", stt), ("llm", llm), ("tts", tts)):
        if value is not None:
            pipe[slot] = str(value).strip()
    p["pipeline"] = pipe
    _patch_config(providers=p)


def save_sidecar_provider(provider_id: str) -> None:
    _patch_providers(sidecar=(provider_id or "").strip())


def get_coding_provider() -> str:
    """The service dev_agent writes code with, or '' to use whatever answers
    background requests.

    Its own setting because coding is the one background job where the model
    matters most and the request is longest — somebody may well want a strong
    coding model there and something cheap and fast for reading the screen."""
    return str(get_providers().get("coding", "") or "").strip()


def save_coding_provider(provider_id: str) -> None:
    _patch_providers(coding=(provider_id or "").strip())


def get_sidecar_first() -> bool:
    """Whether the side-call provider is tried BEFORE Gemini rather than after.

    Off by default: measured in core/gemini.py, the Gemini rungs answer a short
    request in well under a second, and a local model on ordinary hardware does
    not. On means something specific — 'I would rather this stayed on my
    machine, and I accept it being slower' — so it is a choice someone makes,
    never a default they inherit.
    """
    return bool(get_providers().get("sidecar_first", False))


def save_sidecar_first(enabled: bool) -> None:
    _patch_providers(sidecar_first=bool(enabled))


def save_providers(mode: str = None, pipeline: dict = None, creds: dict = None,
                   sidecar: str = None, sidecar_first: bool = None,
                   coding: str = None) -> None:
    """Write the whole providers block in ONE file write.

    The settings panel used to call five setters in a row — one per provider's
    credentials, then the mode, then the pipeline, then the two side-call
    keys — and every one of them was a separate read-modify-write of
    api_keys.json. Five reads and five writes of the same file, in sequence,
    while the panel's own APPLY was already triggering a reconnect that makes
    main.py write to it too. Any interleaving loses whichever key was written
    first, and the one people noticed was the mode: set MY OWN SETUP, save,
    reopen, and it says Gemini again.

    `None` leaves a section alone; `creds` is merged per provider so a panel
    that only edited one does not have to send the others.
    """
    ensure_config_dir()
    data = _read_for_write()

    block = data.get("providers")
    block = _upgrade_ids(dict(block)) if isinstance(block, dict) else {}

    if mode is not None:
        m = str(mode).strip().lower()
        block["mode"] = m if m in (PROVIDER_MODE_GEMINI,
                                   PROVIDER_MODE_PIPELINE) else PROVIDER_MODE_GEMINI
    if pipeline is not None:
        current = block.get("pipeline")
        current = dict(current) if isinstance(current, dict) else {}
        current.update({k: str(v or "").strip() for k, v in pipeline.items()})
        block["pipeline"] = current
    if creds is not None:
        store = block.get("creds")
        store = dict(store) if isinstance(store, dict) else {}
        for pid, values in (creds or {}).items():
            one = store.get(pid)
            one = dict(one) if isinstance(one, dict) else {}
            one.update(values or {})
            store[pid] = one
        block["creds"] = store
    if sidecar is not None:
        block["sidecar"] = str(sidecar or "").strip()
    if sidecar_first is not None:
        block["sidecar_first"] = bool(sidecar_first)
    if coding is not None:
        block["coding"] = str(coding or "").strip()

    data["providers"] = block
    _write_config(data)


# ── Mark 58: how the interface looks (gui/look.py) ───────────────────────────
# One dict under "ui_look", so a new option is one default here and nothing
# else; an unknown or broken value falls back to its default, never an error.
UI_LOOK_DEFAULTS = {
    "panels": "hud",        # hud | classic
    "motion": "full",       # full | calm | off
    "backdrop": "grid",     # grid | hex | stars | plain
    "glow": 70,             # 0-100
    "glass": 55,            # 0-100: how solid the panels are
    "parallax": True,
    "scanlines": True,
    "boot": True,
    "modules": {"systems": True, "windows": True, "network": True,
                "status": True, "tasks": True},
}
_UI_LOOK_CHOICES = {"panels": ("hud", "classic"), "motion": ("full", "calm", "off"),
                    "backdrop": ("grid", "hex", "stars", "plain")}


def get_ui_look() -> dict:
    raw = load_api_keys().get("ui_look")
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, dv in UI_LOOK_DEFAULTS.items():
        v = raw.get(k, dv)
        if k in _UI_LOOK_CHOICES:
            v = str(v).lower()
            v = v if v in _UI_LOOK_CHOICES[k] else dv
        elif isinstance(dv, bool):
            v = bool(v) if isinstance(v, (bool, int)) else dv
        elif isinstance(dv, int):
            try:
                v = max(0, min(100, int(v)))
            except (TypeError, ValueError):
                v = dv
        elif isinstance(dv, dict):
            v = {m: bool(v.get(m, on)) if isinstance(v, dict) else on for m, on in dv.items()}
        out[k] = v
    return out


def save_ui_look(look: dict) -> None:
    _save_flag("ui_look", {k: look[k] for k in UI_LOOK_DEFAULTS if k in look})


# ── WhatsApp Voice/Video Call Routing ────────────────────────────────────────
WHATSAPP_CALL_DEFAULTS = {
    "output_device": "",        # "" = system default; or virtual cable e.g. Voicemeeter Input / CABLE Input
    "input_device": "",         # "" = system default; or Voicemeeter Out B1 / CABLE Output
    "auto_hangup": True,
    "wait_for_reply": True,
    "interactive_reply": True,
    "confirm_before_call": False,
}


def get_whatsapp_call_config() -> dict:
    raw = load_api_keys().get("whatsapp_call")
    raw = raw if isinstance(raw, dict) else {}
    return {
        "output_device": str(raw.get("output_device", "") or "").strip(),
        "input_device": str(raw.get("input_device", "") or "").strip(),
        "auto_hangup": bool(raw.get("auto_hangup", True)),
        "wait_for_reply": bool(raw.get("wait_for_reply", True)),
        "interactive_reply": bool(raw.get("interactive_reply", True)),
        "confirm_before_call": bool(raw.get("confirm_before_call", False)),
    }


def save_whatsapp_call_config(**fields) -> dict:
    cur = get_whatsapp_call_config()
    for k, dv in WHATSAPP_CALL_DEFAULTS.items():
        if k in fields and fields[k] is not None:
            cur[k] = str(fields[k]).strip() if isinstance(dv, str) else bool(fields[k])
    _save_flag("whatsapp_call", cur)
    return cur
