"""
Local wake-word detection for SHAVIS ("Hey Shavis").

Design goals:
  • ZERO cost when the feature is off — openwakeword is imported ONLY inside
    start()/install helpers, never at module load.
  • ZERO latency on the audio path — the microphone callback only does a cheap
    queue push (feed()); inference runs in its own background thread.
  • Pure SHAVIS wake hierarchy — prefers newly trained frontline `hey_shavis_v8.onnx`,
    with `hey_shavis_v3.onnx` as Fallback 1 and `hey_shavis_v2.onnx` as Fallback 2
    (or a user-selected custom `.onnx`).
"""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from core.paths import app_dir, data, is_compiled, pip_install_argv, resource

CUSTOM_WAKE_WORD = "Hey Shavis"
WAKE_MODEL_PRIMARY_NAME = "hey_shavis_v8.onnx"
WAKE_MODEL_FALLBACK1_NAME = "hey_shavis_v3.onnx"
WAKE_MODEL_FALLBACK2_NAME = "hey_shavis_v2.onnx"
WAKE_MODEL_FALLBACK_NAME = WAKE_MODEL_FALLBACK1_NAME  # backwards-compatible alias

# Default 0.35 (down from 0.50) balances sensitivity & low false triggers; tunable in Wake Settings.
DEFAULT_THRESHOLD = 0.35
SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # OpenWakeWord native 80 ms frame @ 16 kHz

ACTIVE_WAKE_WORD = CUSTOM_WAKE_WORD


def _find_model_file(filename: str) -> Path | None:
    for base in (data("models"), resource("models")):
        p = base / filename
        if p.is_file():
            return p
    return None


def _candidate_shavis_models(custom_path: str = "") -> list[Path]:
    cands: list[Path] = []
    if custom_path:
        cp = Path(custom_path).expanduser()
        if cp.is_file() and cp.stat().st_size > 1024:
            cands.append(cp)
    for base in (data("models"), resource("models")):
        for fname in (
            WAKE_MODEL_PRIMARY_NAME,
            WAKE_MODEL_FALLBACK1_NAME,
            WAKE_MODEL_FALLBACK2_NAME,
            "hey_shavis.onnx",
            "hey_sakvis.onnx",
        ):
            p = base / fname
            if p.is_file() and p.stat().st_size > 1024 and p not in cands:
                cands.append(p)
    return cands


def _resolve_custom_path(custom_path: str = "") -> Path:
    cands = _candidate_shavis_models(custom_path)
    if cands:
        return cands[0]
    return resource("models", WAKE_MODEL_PRIMARY_NAME)


CUSTOM_WAKE_MODEL_PATH = _resolve_custom_path()


def _phrase_for_model(model_id_or_path: str) -> str:
    low = Path(model_id_or_path).stem.lower()
    if "shavis" in low:
        return "Hey Shavis"
    if "sakvis" in low:
        return "Hey Sakvis"
    cleaned = low
    for suffix in ("_v8", "_v7", "_v6", "_v5", "_v4", "_v3", "_v2", "_v1"):
        cleaned = cleaned.replace(suffix, "")
    cleaned = cleaned.replace("_", " ").strip()
    return cleaned.title() if cleaned else CUSTOM_WAKE_WORD


def _oww_search_dirs() -> list[Path]:
    """Candidate directories that may hold OpenWakeWord base ONNX/TFLite feature extractors."""
    dirs: list[Path] = []
    try:
        import openwakeword
        d = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if d.is_dir():
            dirs.append(d)
    except Exception:
        pass
    for base in (
        resource("openwakeword", "resources", "models"),
        app_dir() / "openwakeword" / "resources" / "models",
        app_dir() / "_internal" / "openwakeword" / "resources" / "models",
        app_dir() / "dist" / "SHAVIS" / "openwakeword" / "resources" / "models",
        data("models"),
        resource("models"),
        app_dir() / "models",
        app_dir() / "_internal" / "models",
    ):
        if base.is_dir() and base not in dirs:
            dirs.append(base)
    return dirs


def _oww_models_dir() -> Path | None:
    for d in _oww_search_dirs():
        if (any(d.glob("melspectrogram*.onnx")) or any(d.glob("melspectrogram*.tflite"))) and (
            any(d.glob("embedding_model*.onnx")) or any(d.glob("embedding_model*.tflite"))
        ):
            return d
    dirs = _oww_search_dirs()
    return dirs[0] if dirs else None


def _resolve_oww_feature_paths() -> tuple[str | None, str | None]:
    """Find explicit paths to melspectrogram.onnx & embedding_model.onnx (supports relocated site-packages)."""
    mel_path: str | None = None
    emb_path: str | None = None
    for d in _oww_search_dirs():
        if mel_path is None:
            cand = d / "melspectrogram.onnx"
            if cand.is_file():
                mel_path = str(cand)
        if emb_path is None:
            cand = d / "embedding_model.onnx"
            if cand.is_file():
                emb_path = str(cand)
        if mel_path and emb_path:
            break
    return mel_path, emb_path


def _has_oww_base_features() -> bool:
    """True when OpenWakeWord's melspectrogram & embedding feature extractors exist."""
    mel_path, emb_path = _resolve_oww_feature_paths()
    if mel_path and emb_path:
        return True
    for d in _oww_search_dirs():
        has_mel = any(d.glob("melspectrogram*.onnx")) or any(d.glob("melspectrogram*.tflite"))
        has_emb = any(d.glob("embedding_model*.onnx")) or any(d.glob("embedding_model*.tflite"))
        if has_mel and has_emb:
            return True
    return False


def resolve_wake_models(model_choice: str = "auto", custom_path: str = "") -> tuple[list[str], str, str]:
    """Return (list_of_model_args_for_oww, display_phrase, model_label)."""
    choice = (model_choice or "auto").strip().lower()
    if choice not in ("auto", "custom", "hey_shavis", "hey_shavis_v8", "hey_shavis_v3", "hey_shavis_v2"):
        choice = "auto"

    if choice == "custom" and custom_path:
        cp = Path(custom_path).expanduser()
        if cp.is_file() and cp.stat().st_size > 1024:
            return [str(cp)], _phrase_for_model(str(cp)), cp.name

    v8 = _find_model_file(WAKE_MODEL_PRIMARY_NAME)
    v3 = _find_model_file(WAKE_MODEL_FALLBACK1_NAME)
    v2 = _find_model_file(WAKE_MODEL_FALLBACK2_NAME)
    base = _find_model_file("hey_shavis.onnx")
    sak = _find_model_file("hey_sakvis.onnx")

    if choice in ("hey_shavis", "hey_shavis_v8"):
        primary = v8 or v3 or v2 or base or sak
        if primary is not None:
            return [str(primary)], _phrase_for_model(primary.name), f"{primary.name} (Frontline)"

    if choice == "hey_shavis_v3":
        fb1 = v3 or v8 or v2 or base or sak
        if fb1 is not None:
            return [str(fb1)], _phrase_for_model(fb1.name), f"{fb1.name} (Fallback 1)"

    if choice == "hey_shavis_v2":
        fb2 = v2 or v3 or v8 or base or sak
        if fb2 is not None:
            return [str(fb2)], _phrase_for_model(fb2.name), f"{fb2.name} (Fallback 2)"

    # Auto mode: Frontline (v8) -> Fallback 1 (v3) -> Fallback 2 (v2)
    ordered = [m for m in (v8, v3, v2) if m is not None]
    if not ordered:
        ordered = [m for m in (base, sak) if m is not None]
    if len(ordered) >= 2:
        parts = []
        for idx, m in enumerate(ordered):
            role = "Frontline" if idx == 0 else f"Fallback {idx}"
            parts.append(f"{m.name} ({role})")
        return [str(m) for m in ordered], CUSTOM_WAKE_WORD, " + ".join(parts)
    if len(ordered) == 1:
        p = ordered[0]
        return [str(p)], _phrase_for_model(p.name), f"{p.name} (Frontline)"

    cands = _candidate_shavis_models(custom_path if choice == "custom" else "")
    if cands:
        p = cands[0]
        return [str(p)], _phrase_for_model(str(p)), f"{p.name} (Frontline)"

    default_path = resource("models", WAKE_MODEL_PRIMARY_NAME)
    return [str(default_path)], CUSTOM_WAKE_WORD, default_path.name


def resolve_wake_model(model_choice: str = "auto", custom_path: str = "") -> tuple[str, str, str]:
    """Return (primary_model_arg_for_oww, display_phrase, model_label)."""
    paths, phrase, label = resolve_wake_models(model_choice, custom_path)
    return paths[0], phrase, label


def list_available_wake_models() -> list[dict]:
    """Enumerate available SHAVIS wake models for the UI selector."""
    has_v8 = _find_model_file(WAKE_MODEL_PRIMARY_NAME) is not None
    has_v3 = _find_model_file(WAKE_MODEL_FALLBACK1_NAME) is not None
    has_v2 = _find_model_file(WAKE_MODEL_FALLBACK2_NAME) is not None
    tier_names = [
        lbl for ok, lbl in (
            (has_v8, WAKE_MODEL_PRIMARY_NAME),
            (has_v3, WAKE_MODEL_FALLBACK1_NAME),
            (has_v2, WAKE_MODEL_FALLBACK2_NAME),
        ) if ok
    ]
    if len(tier_names) >= 2:
        roles = [f"{n} ({'Frontline' if i == 0 else f'FB{i}'})" for i, n in enumerate(tier_names)]
        auto_desc = f"Auto ({' → '.join(roles)})"
    elif tier_names:
        auto_desc = f"Auto (Main: {tier_names[0]})"
    else:
        auto_desc = f"Auto (Hey Shavis: {WAKE_MODEL_PRIMARY_NAME})"

    items: list[dict] = [{"id": "auto", "label": auto_desc}]
    if has_v8:
        items.append({"id": "hey_shavis", "label": f"Frontline Only ({WAKE_MODEL_PRIMARY_NAME})"})
    if has_v3:
        items.append({"id": "hey_shavis_v3", "label": f"Fallback 1 Only ({WAKE_MODEL_FALLBACK1_NAME})"})
    if has_v2:
        items.append({"id": "hey_shavis_v2", "label": f"Fallback 2 Only ({WAKE_MODEL_FALLBACK2_NAME})"})
    items.append({"id": "custom", "label": "Custom .onnx Wake Model..."})
    return items


def is_installed() -> bool:
    """True if the openwakeword package is importable (no model check)."""
    try:
        import importlib.util
        return importlib.util.find_spec("openwakeword") is not None
    except Exception:
        return False


def is_ready(model_choice: str = "auto", custom_path: str = "") -> bool:
    """True if openwakeword is installed AND required feature + SHAVIS wake ONNX models exist."""
    if not is_installed():
        return False
    if not _has_oww_base_features():
        return False
    return bool(_candidate_shavis_models(custom_path))


def install_and_download(logger: Callable[[str], None] = print,
                         notify: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """One-click setup: install openwakeword (source builds) & download base feature extractors."""
    _tell = notify or (lambda _msg: None)
    try:
        if not is_installed():
            cmd = pip_install_argv("openwakeword")
            if cmd is None:
                return False, "openwakeword runtime is missing from this packaged build."
            logger("Wake word: installing openwakeword (one-time)…")
            _tell("Wake word: installing openwakeword (one-time)…")
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                return False, f"pip install failed: {tail[0][:160]}"
        logger("Wake word: downloading OpenWakeWord feature models…")
        _tell("Wake word: downloading OpenWakeWord feature models…")
        try:
            import openwakeword.utils as _u
            if not _has_oww_base_features():
                try:
                    _u.download_models([])
                except Exception:
                    target_dir = data("models")
                    target_dir.mkdir(parents=True, exist_ok=True)
                    _u.download_models(["hey_jarvis_v0.1"], target_directory=str(target_dir))
        except Exception as e:
            if not _has_oww_base_features():
                return False, f"model download failed: {e}"

        if not is_ready():
            return False, "installed, but the Hey Shavis wake model could not be loaded."
        logger("Wake word: ready.")
        return True, "Hey Shavis wake word installed and ready."
    except Exception as e:
        return False, f"setup error: {e}"


class _WakeAudioConditioner:
    """DC/rumble removal + soft wake-only AGC (NO harsh gate chopping word onsets)."""

    def __init__(self, target_rms: float = 0.14):
        self.target_rms = float(target_rms)
        self.gain = 1.0
        self._prev_x = 0.0
        self._prev_y = 0.0

    def reset(self) -> None:
        self.gain = 1.0
        self._prev_x = 0.0
        self._prev_y = 0.0

    def process(self, blk_int16, agc_enabled: bool = True):
        import numpy as np

        x = np.asarray(blk_int16, dtype=np.float32).reshape(-1) / 32768.0
        if x.size == 0:
            return np.empty(0, dtype=np.int16)

        # Single-pole ~60 Hz high-pass filter clears mic DC offset & fan rumble
        y = np.empty_like(x)
        px, py = self._prev_x, self._prev_y
        a = 0.976
        for i, v in enumerate(x):
            py = a * (py + v - px)
            px = v
            y[i] = py
        self._prev_x, self._prev_y = px, py

        if not agc_enabled:
            return np.clip(y * 32767.0, -32768, 32767).astype(np.int16)

        rms = float(np.sqrt(np.mean(y * y)))
        # Only lift signals above very soft speech floor so silence isn't amplified into static
        if rms > 0.0025:
            want = max(0.5, min(14.0, self.target_rms / rms))
            rate = 0.30 if want < self.gain else 0.14
            self.gain += (want - self.gain) * rate
        else:
            self.gain += (1.0 - self.gain) * 0.03

        out = np.tanh(y * self.gain * 1.15) * 0.87
        return np.clip(out * 32767.0, -32768, 32767).astype(np.int16)


class WakeWordDetector:
    """
    Runs local ONNX wake detection on a dedicated background thread.
    Microphone callbacks stay non-blocking via feed().
    """

    def __init__(
        self,
        on_detect: Callable[..., None],
        threshold: float = DEFAULT_THRESHOLD,
        model_choice: str = "auto",
        custom_model_path: str = "",
        wake_agc: bool = True,
        cooldown_sec: float = 2.0,
        logger: Callable[[str], None] = print,
        notify: Callable[[str], None] | None = None,
    ):
        self._on_detect = on_detect
        self._threshold = max(0.10, min(0.90, float(threshold)))
        self._model_choice = (model_choice or "auto").strip().lower()
        self._custom_model_path = (custom_model_path or "").strip()
        self._wake_agc = bool(wake_agc)
        self._cooldown_sec = max(0.5, min(10.0, float(cooldown_sec)))
        self._logger = logger
        self._notify = notify or (lambda _msg: None)

        self._queue: queue.Queue = queue.Queue(maxsize=80)
        self._thread: threading.Thread | None = None
        self._running = False
        self._model = None
        self._ready = False
        self._cond = _WakeAudioConditioner()

        self._active_phrase = CUSTOM_WAKE_WORD
        self._active_model_label = ""
        self._last_score = 0.0
        self._peak_score = 0.0
        self._frames = 0
        self._detections = 0
        self._last_detect_ts = 0.0
        self._last_error = ""
        self._reset_requested = False
        self._model_baselines: dict[str, float] = {}
        self._uncalibrated_models: set[str] = set()
        self._stat_lock = threading.Lock()

    def start(self) -> bool:
        """Load the configured ONNX model and spawn the detector thread."""
        global ACTIVE_WAKE_WORD
        if self._running:
            return True
        try:
            from openwakeword.model import Model

            model_paths, phrase, label = resolve_wake_models(
                self._model_choice, self._custom_model_path
            )
            valid_paths = [p for p in model_paths if Path(p).is_file() and Path(p).stat().st_size > 1024]
            if not valid_paths:
                cands = _candidate_shavis_models()
                valid_paths = [str(p) for p in cands]
                if valid_paths:
                    label = " + ".join(Path(p).name for p in valid_paths)

            if not valid_paths:
                raise FileNotFoundError(
                    f"No valid Hey Shavis .onnx model found (checked {model_paths})."
                )

            mel_path, emb_path = _resolve_oww_feature_paths()
            if not mel_path or not emb_path:
                # Ensure base ONNX feature extractors are present cleanly
                if not _has_oww_base_features():
                    install_and_download(logger=self._logger, notify=self._notify)
                    mel_path, emb_path = _resolve_oww_feature_paths()

            def _build_oww(paths_to_load: list[str]):
                kw: dict = {"wakeword_models": paths_to_load, "inference_framework": "onnx"}
                if mel_path:
                    kw["melspec_model_path"] = mel_path
                if emb_path:
                    kw["embedding_model_path"] = emb_path
                return Model(**kw)

            last_err: Exception | None = None
            loaded_paths: list[str] = []
            try:
                self._model = _build_oww(valid_paths)
                loaded_paths = valid_paths
            except Exception as batch_err:
                last_err = batch_err
                # Isolate any single broken/corrupted .onnx so remaining fallback tiers still work
                for cand in valid_paths + [str(c) for c in _candidate_shavis_models() if str(c) not in valid_paths]:
                    try:
                        _probe = _build_oww([cand])
                        loaded_paths.append(cand)
                        if len(loaded_paths) == 1:
                            self._model = _probe
                    except Exception as sub_err:
                        last_err = sub_err
                        self._logger(f"Wake word: skipped broken model {Path(cand).name} — {sub_err}")
                if not loaded_paths:
                    raise last_err
                if len(loaded_paths) > 1:
                    self._model = _build_oww(loaded_paths)
                label = " + ".join(Path(p).name for p in loaded_paths)
                phrase = _phrase_for_model(loaded_paths[0])

            self._active_phrase = phrase
            self._active_model_label = label
            ACTIVE_WAKE_WORD = phrase

            # Probe 16 frames of digital silence to detect uncalibrated high-baseline models
            # (e.g., models exported without ACAV100M negatives that idle around 0.4+ on silence)
            self._model_baselines = {}
            self._uncalibrated_models = set()
            try:
                import numpy as _np
                _z = _np.zeros(FRAME_SAMPLES, dtype=_np.int16)
                _last_sc = {}
                for _ in range(16):
                    _last_sc = self._model.predict(_z)
                self._model.reset()
                if isinstance(_last_sc, dict):
                    for mk, mv in _last_sc.items():
                        base_v = float(mv)
                        self._model_baselines[mk] = base_v
                        if base_v >= 0.15:
                            self._uncalibrated_models.add(mk)
                    if self._uncalibrated_models:
                        bad_desc = ", ".join(
                            f"{k} (silence={self._model_baselines[k]:.2f})"
                            for k in sorted(self._uncalibrated_models)
                        )
                        self._logger(
                            f"Wake word: high resting bias on {bad_desc} — applying baseline normalization"
                            f"{' and deferring active triggers to fallback tiers' if len(self._uncalibrated_models) < len(self._model_baselines) else ''}."
                        )
            except Exception:
                self._model_baselines = {}
                self._uncalibrated_models = set()
        except Exception as e:
            self._last_error = str(e)
            self._logger(f"Wake word: could not load model — {e}")
            self._notify(f"Wake word unavailable ({e}) — use WAKE NOW button or check Wake Settings.")
            self._model = None
            return False

        self._cond.reset()
        with self._stat_lock:
            self._last_score = 0.0
            self._peak_score = 0.0
            self._frames = 0
            self._detections = 0
        self._last_detect_ts = 0.0
        self._running = True
        self._ready = True
        self._last_error = ""
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        self._logger(
            f"Wake word: listening for '{self._active_phrase}' "
            f"[{self._active_model_label}, threshold={self._threshold:.2f}, agc={self._wake_agc}]."
        )
        return True

    def stop(self) -> None:
        self._running = False
        self._ready = False
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        self._model = None

    def reset(self) -> None:
        """Clear pending audio frames and reset internal model state safely."""
        self._drain()
        self._cond.reset()
        self._reset_requested = True

    def update_config(
        self,
        threshold: float | None = None,
        wake_agc: bool | None = None,
        cooldown_sec: float | None = None,
        model_choice: str | None = None,
        custom_model_path: str | None = None,
    ) -> None:
        need_restart = False
        if threshold is not None:
            self._threshold = max(0.10, min(0.90, float(threshold)))
        if wake_agc is not None:
            self._wake_agc = bool(wake_agc)
        if cooldown_sec is not None:
            self._cooldown_sec = max(0.5, min(10.0, float(cooldown_sec)))
        if model_choice is not None:
            mc = (model_choice or "auto").strip().lower()
            if mc != self._model_choice:
                self._model_choice = mc
                need_restart = True
        if custom_model_path is not None:
            cp = (custom_model_path or "").strip()
            if cp != self._custom_model_path:
                self._custom_model_path = cp
                if self._model_choice in ("auto", "custom"):
                    need_restart = True
        if need_restart and self._running:
            self.stop()
            self.start()

    def status(self) -> dict:
        with self._stat_lock:
            return {
                "running": self._running,
                "ready": self._ready,
                "active_phrase": self._active_phrase,
                "model_label": self._active_model_label,
                "model_choice": self._model_choice,
                "threshold": self._threshold,
                "wake_agc": self._wake_agc,
                "cooldown_sec": self._cooldown_sec,
                "last_score": round(self._last_score, 4),
                "peak_score": round(self._peak_score, 4),
                "frames": self._frames,
                "detections": self._detections,
                "last_error": self._last_error,
            }

    def reset_peak(self) -> None:
        with self._stat_lock:
            self._peak_score = 0.0

    @property
    def ready(self) -> bool:
        return self._ready

    def feed(self, frame_int16) -> None:
        """Called from the mic callback (real-time thread). Non-blocking."""
        if not self._running:
            return
        try:
            data_arr = frame_int16[:, 0].copy() if getattr(frame_int16, "ndim", 1) > 1 else frame_int16.copy()
            self._queue.put_nowait(data_arr)
        except queue.Full:
            pass
        except Exception:
            pass

    def _fire_detect(self, score: float) -> None:
        try:
            self._on_detect(score)
        except TypeError:
            self._on_detect()

    def _loop(self) -> None:
        import numpy as np

        buf = np.empty(0, dtype=np.int16)
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running:
                    break
                if self._reset_requested:
                    self._reset_requested = False
                    buf = np.empty(0, dtype=np.int16)
                    if self._model is not None:
                        self._model.reset()

                clean = self._cond.process(frame, agc_enabled=self._wake_agc)
                if clean.size == 0:
                    continue
                buf = clean if buf.size == 0 else np.concatenate([buf, clean])

                while len(buf) >= FRAME_SAMPLES and self._running:
                    chunk = buf[:FRAME_SAMPLES]
                    buf = buf[FRAME_SAMPLES:]

                    scores = self._model.predict(chunk)
                    score = 0.0
                    if isinstance(scores, dict) and scores:
                        match_word = self._active_phrase.split()[-1].lower()
                        for k, v in scores.items():
                            raw_v = float(v)
                            if k in self._uncalibrated_models:
                                base_v = self._model_baselines.get(k, 0.0)
                                eff_v = max(0.0, (raw_v - base_v) / max(0.05, 1.0 - base_v))
                                # When healthy calibrated fallback tiers exist, require strong surge above baseline
                                if len(self._uncalibrated_models) < len(self._model_baselines) and raw_v < 0.78:
                                    eff_v = min(eff_v, 0.28)
                            else:
                                eff_v = raw_v
                            kl = k.lower()
                            if match_word in kl or "shavis" in kl or "sakvis" in kl:
                                score = max(score, eff_v)
                        if score == 0.0:
                            score = max(
                                max(0.0, (float(v) - self._model_baselines.get(k, 0.0)) / max(0.05, 1.0 - self._model_baselines.get(k, 0.0)))
                                if k in self._uncalibrated_models else float(v)
                                for k, v in scores.items()
                            )

                    with self._stat_lock:
                        self._frames += 1
                        self._last_score = score
                        if score > self._peak_score:
                            self._peak_score = score

                    now = time.monotonic()
                    if score >= self._threshold and (now - self._last_detect_ts) >= self._cooldown_sec:
                        self._last_detect_ts = now
                        with self._stat_lock:
                            self._detections += 1
                        self._drain()
                        buf = np.empty(0, dtype=np.int16)
                        try:
                            self._model.reset()
                        except Exception:
                            pass
                        try:
                            self._fire_detect(score)
                        except Exception as e:
                            self._logger(f"Wake word: on_detect error — {e}")
                        break
            except Exception as e:
                self._last_error = str(e)
                self._logger(f"Wake word: inference error — {e}")

    def _drain(self) -> None:
        try:
            while True:
                self._queue.get_nowait()
        except Exception:
            pass

