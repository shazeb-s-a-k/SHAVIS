"""
Screen & webcam capture for SHAVIS vision.

Provides the two capture entry points main.py uses — `_capture_screen()` and
`_capture_camera()` — plus their helpers (compression, camera auto-detection,
config access). main.py grabs a frame here on demand, then injects it into the
main Gemini Live session; there is no separate vision session here.
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

try:
    import cv2
    _CV2 = True
except ImportError:
    _CV2 = False

try:
    import mss
    import mss.tools
    _MSS = True
except ImportError:
    _MSS = False

try:
    import PIL.Image
    _PIL = True
except ImportError:
    _PIL = False


from core.paths import api_keys_file, data_dir, plugin_data


def _base_dir() -> Path:
    return data_dir()


_BASE        = _base_dir()
_CONFIG_PATH = api_keys_file()


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_config_key(key: str, value) -> None:
    try:
        cfg = _load_config()
        cfg[key] = value
        _CONFIG_PATH.write_text(json.dumps(cfg, indent=4), encoding="utf-8")
    except Exception as e:
        print(f"[Vision] ⚠️  Could not save config key '{key}': {e}")


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()


_IMG_MAX_W = 1280
_IMG_MAX_H = 720
_JPEG_Q    = 82
_SCAN_CACHE = Path(tempfile.gettempdir()) / "shavis_hardware_scan.jpg"


def _compress(
    img_bytes: bytes,
    source_format: str = "PNG",
    max_w: int = _IMG_MAX_W,
    max_h: int = _IMG_MAX_H,
    quality: int = _JPEG_Q,
) -> tuple[bytes, str]:
    if not _PIL:
        return img_bytes, f"image/{source_format.lower()}"

    try:
        img = PIL.Image.open(io.BytesIO(img_bytes)).convert("RGB")
        img.thumbnail((max_w, max_h), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality, optimize=False)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        print(f"[Vision] ⚠️  Image compress failed: {e}")
        return img_bytes, f"image/{source_format.lower()}"


def _capture_screen() -> tuple[bytes, str]:

    if not _MSS:
        raise RuntimeError("mss is not installed. Run: pip install mss")

    try:
        from core import screenview
        from memory.config_manager import is_app_shielded
        app, title, _, _ = screenview._foreground()
        if is_app_shielded(app, title):
            raise PermissionError(
                f"SI Privacy Shield blocked screen capture of protected window '{app or title}'."
            )
    except PermissionError:
        raise
    except Exception:
        pass

    with mss.mss() as sct:
        monitors = sct.monitors          # [0] = all combined, [1..n] = real screens
        target   = monitors[1] if len(monitors) > 1 else monitors[0]
        shot     = sct.grab(target)
        png      = mss.tools.to_png(shot.rgb, shot.size)

    return _compress(png, "PNG")


def _cv2_backend() -> int:
    """Return the best OpenCV camera backend for the current OS."""
    if not _CV2:
        return 0
    os_name = _get_os()
    if os_name == "windows":
        return cv2.CAP_DSHOW
    if os_name == "mac":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_ANY


def _probe_camera(index: int, backend: int, warmup: int = 5) -> bool:

    if not _CV2:
        return False
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap.release()
        return False
    for _ in range(warmup):
        cap.read()
    ret, frame = cap.read()
    cap.release()
    if not ret or frame is None:
        return False
    return bool(np.mean(frame) > 8)


def _detect_camera_index() -> int:

    backend = _cv2_backend()
    print("[Vision] 🔍 Auto-detecting camera...")
    for idx in range(6):
        if _probe_camera(idx, backend):
            print(f"[Vision] ✅ Camera found at index {idx}")
            _save_config_key("camera_index", idx)
            return idx
        print(f"[Vision] ⚠️  Camera index {idx}: no usable frame")

    print("[Vision] ⚠️  No camera found — defaulting to index 0")
    _save_config_key("camera_index", 0)
    return 0


def _get_camera_index() -> int:
    cfg = _load_config()
    if "camera_index" in cfg:
        return int(cfg["camera_index"])
    return _detect_camera_index()


def _capture_camera() -> tuple[bytes, str]:
    if not _CV2:
        raise RuntimeError("OpenCV (cv2) is not installed. Run: pip install opencv-python")

    index   = _get_camera_index()
    backend = _cv2_backend()
    cap     = cv2.VideoCapture(index, backend)

    if not cap.isOpened():
        raise RuntimeError(f"Camera index {index} could not be opened.")

    for _ in range(10):
        cap.read()

    ret, frame = cap.read()
    cap.release()

    if not ret or frame is None:
        raise RuntimeError("Camera returned no frame.")

    if _PIL:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = PIL.Image.fromarray(rgb)
        img.thumbnail((_IMG_MAX_W, _IMG_MAX_H), PIL.Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=_JPEG_Q)
        return buf.getvalue(), "image/jpeg"

    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, _JPEG_Q])
    return buf.tobytes(), "image/jpeg"


def _capture_whiteboard() -> tuple[bytes, str]:
    """Load the latest live whiteboard snapshot from canonical plugin_data or legacy locations."""
    candidates = [
        plugin_data("whiteboard_snapshot.jpg"),
        _BASE / "plugins" / "whiteboard_snapshot.jpg",
        _BASE / "plugins_data" / "whiteboard_snapshot.jpg",
        Path(__file__).resolve().parent.parent / "plugins" / "whiteboard_snapshot.jpg",
    ]
    existing = [p for p in candidates if p.is_file() and p.stat().st_size > 200]
    if not existing:
        raise RuntimeError(
            "No live whiteboard snapshot found yet. Open Interactive Whiteboard and draw or write on it first."
        )
    newest = max(existing, key=lambda p: p.stat().st_mtime)
    raw = newest.read_bytes()
    return _compress(raw, "JPEG", max_w=1600, max_h=1200, quality=90)


def _capture_learning() -> tuple[bytes, str]:
    """Load the latest Smart Learning Studio annotated page / formula snapshot."""
    candidates = [
        plugin_data("learning_snapshot.jpg"),
        Path(tempfile.gettempdir()) / "shavis_visual_extract.jpg",
    ]
    existing = [p for p in candidates if p.is_file() and p.stat().st_size > 200]
    if not existing:
        raise RuntimeError(
            "No Smart Learning page or formula image found yet. Load a PDF or scan a page in Smart Learning first."
        )
    newest = max(existing, key=lambda p: p.stat().st_mtime)
    raw = newest.read_bytes()
    return _compress(raw, "JPEG", max_w=1600, max_h=1200, quality=90)


def _capture_scanner(use_cached: bool = False) -> tuple[bytes, str]:
    """Acquire a document page from a connected WIA hardware scanner (or load last scan).

    Tries direct unattended WIA scanner transfer first so voice commands work
    hands-free, then falls back to the standard Windows WIA Scan Dialog. Saves a
    copy to `_SCAN_CACHE` (shared with Smart Learning Studio) and compresses it
    at higher document resolution (1600x1200) for clear OCR/reading.
    """
    if use_cached:
        if not _SCAN_CACHE.is_file():
            raise RuntimeError("No recent scanned document found. Place a page on the scanner and ask me to scan it first.")
        return _compress(_SCAN_CACHE.read_bytes(), "JPEG", max_w=1600, max_h=1200, quality=88)

    if _get_os() != "windows":
        raise RuntimeError("Hardware WIA scanning is only supported on Windows.")

    import time as _t
    try:
        import pythoncom  # type: ignore
        import win32com.client  # type: ignore
    except ImportError as exc:
        raise RuntimeError("Missing pywin32 for hardware scanner communication.") from exc

    WIA_FORMAT_JPEG = "{B96B3CAE-0728-11D3-9D7B-0000F81EF32E}"
    coinit = False
    image = None
    last_err = None
    try:
        pythoncom.CoInitialize()
        coinit = True

        # 1. Try direct flatbed/feeder acquisition on the first connected WIA Scanner (Type == 2)
        try:
            dm = win32com.client.Dispatch("WIA.DeviceManager")
            for info in dm.DeviceInfos:
                if int(getattr(info, "Type", 0)) == 2:
                    dev = info.Connect()
                    if dev.Items.Count >= 1:
                        item = dev.Items(1)
                        try:
                            image = item.Transfer(WIA_FORMAT_JPEG)
                        except Exception:
                            image = item.Transfer()
                        if image is not None:
                            break
        except Exception as e:
            last_err = e

        # 2. Fall back to WIA CommonDialog so multi-page/feeder drivers show their dialog
        if image is None:
            try:
                wia = win32com.client.Dispatch("WIA.CommonDialog")
                image = wia.ShowAcquireImage(1, 1, 1, WIA_FORMAT_JPEG, False, True, False)
            except Exception as e:
                last_err = e

        if image is None:
            # If user asked to scan when no live scanner responded, use a fresh Smart Learning scan (<10 min) if present
            if _SCAN_CACHE.is_file() and (_t.time() - _SCAN_CACHE.stat().st_mtime) < 600:
                return _compress(_SCAN_CACHE.read_bytes(), "JPEG", max_w=1600, max_h=1200, quality=88)
            detail = f" ({last_err})" if last_err else ""
            raise RuntimeError(f"No hardware scanner image acquired{detail}.")

        tmp_raw = _SCAN_CACHE.with_suffix(".raw.tmp")
        if tmp_raw.exists():
            tmp_raw.unlink()
        image.SaveFile(str(tmp_raw))
        raw_bytes = tmp_raw.read_bytes()
        tmp_raw.unlink(missing_ok=True)
        compressed, mime = _compress(raw_bytes, "JPEG", max_w=1600, max_h=1200, quality=88)
        _SCAN_CACHE.write_bytes(compressed)
        return compressed, mime
    finally:
        if coinit:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
