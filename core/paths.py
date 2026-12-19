"""
core/paths.py — Canonical application & persistent user-data paths for SHAVIS.

Separates read-only application binaries/resources (`app_dir()`, `resource()`)
from persistent user data (`data_dir()`), so upgrading or reinstalling
SHAVIS via setup.exe, switching between portable `.exe` and installed builds,
or pulling new source code never fragments or overwrites user memories, API
keys, routines, certs, or plugin state.

Standard `data_dir()` locations:
    Windows : %LOCALAPPDATA%\\SHAVIS
    macOS   : ~/Library/Application Support/SHAVIS
    Linux   : $XDG_DATA_HOME/SHAVIS  (fallback ~/.local/share/SHAVIS)

Overrides:
    - `SHAVIS_DATA_DIR` env var overrides `data_dir()` (used for testing/custom storage).
    - Creating an empty `.portable` file next to `app_dir()` keeps data in `app_dir()`.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Iterable, Optional

APP_ID = "SHAVIS"
LEGACY_APP_IDS: tuple[str, ...] = ("Jarvis", "Shavis")

_SOURCE_ROOT = Path(__file__).resolve().parent.parent
_MIGRATE_LOCK = threading.RLock()
_MIGRATED_ROOTS: set[str] = set()

_PLUGIN_DATA_FILES: tuple[str, ...] = (
    "learning_state.json",
    "whiteboard_state.json",
    "budget_data.json",
    "budget_export.csv",
    "clipboard_history.json",
    "notes_data.json",
    "tasks_data.json",
    "planner_data.json",
)


def is_compiled() -> bool:
    """True inside a frozen build (PyInstaller, Nuitka)."""
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """The folder where the running executable / source repo lives."""
    return Path(sys.executable).parent if is_compiled() else _SOURCE_ROOT


def standard_data_dir() -> Path:
    """OS-standard persistent per-user application data directory for SHAVIS."""
    sys_name = platform.system()
    if sys_name == "Windows":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_ID
    if sys_name == "Darwin":
        return Path.home() / "Library" / "Application Support" / APP_ID
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return base / APP_ID


def data_dir() -> Path:
    """Canonical folder where persistent user config, memory, routines, and plugin data live."""
    override = os.environ.get("SHAVIS_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    try:
        if (app_dir() / ".portable").exists():
            return app_dir()
    except Exception:
        pass
    return standard_data_dir()


def resource(*parts: str) -> Path:
    """A read-only asset shipped with the program (e.g. core/prompt.txt, models/*)."""
    base = Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", None) else _SOURCE_ROOT
    cand = base.joinpath(*parts)
    if cand.exists():
        return cand
    alt = app_dir().joinpath(*parts)
    return alt if alt.exists() else cand


def data(*parts: str) -> Path:
    """A path under data_dir(). The parent folder is NOT created."""
    return data_dir().joinpath(*parts)


def config_dir() -> Path:
    return data("config")


def memory_dir() -> Path:
    return data("memory")


def api_keys_file() -> Path:
    """config/api_keys.json — persistent settings & API configuration."""
    return data("config", "api_keys.json")


def long_term_memory_file() -> Path:
    """memory/long_term.json — persistent user long-term memory."""
    return data("memory", "long_term.json")


def routines_file() -> Path:
    """memory/routines.json — scheduled autonomous routines."""
    return data("memory", "routines.json")


def tasks_dir() -> Path:
    return data("memory", "tasks")


def reports_dir() -> Path:
    return data("reports")


def certs_dir() -> Path:
    return data("config", "certs")


def project_briefs_dir() -> Path:
    return data("config", "project_briefs")


def plugins_data_dir() -> Path:
    return data("plugins_data")


def plugin_data(filename: str) -> Path:
    return data("plugins_data", filename)


def skills_data_dir() -> Path:
    return data("skills")


def custom_skills_dir() -> Path:
    return data("skills", "custom")


def skills_db_file() -> Path:
    return data("skills", "skills.db")


def uploads_dir() -> Path:
    for candidate in (
        Path.home() / "Downloads" / "SHAVIS Uploads",
        Path.home() / "Documents" / "SHAVIS Uploads",
        data("uploads"),
    ):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except Exception:
            pass
    return data("uploads")


def ensure_data_dirs() -> None:
    """Create standard persistent subdirectories under data_dir()."""
    for d in (config_dir(), memory_dir(), plugins_data_dir(), custom_skills_dir()):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass


# ── Legacy Non-Destructive Migration ──────────────────────────────────────────

def _norm_key(p: Path) -> str:
    try:
        return str(p.resolve()).lower()
    except Exception:
        return str(p).lower()


def legacy_candidate_dirs(include_system: bool = True) -> list[Path]:
    """Candidate directories from prior portable `.exe` or older installer runs."""
    candidates: list[Path] = []
    seen: set[str] = {_norm_key(data_dir())}

    def _add(p: Optional[Path]) -> None:
        if p is None:
            return
        k = _norm_key(p)
        if k in seen:
            return
        try:
            if p.is_dir():
                seen.add(k)
                candidates.append(p)
        except Exception:
            pass

    _add(app_dir())
    if _SOURCE_ROOT != app_dir():
        _add(_SOURCE_ROOT)

    if include_system:
        if platform.system() == "Windows":
            local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
            _add(local / "Programs" / "SHAVIS")
            for leg in LEGACY_APP_IDS:
                _add(local / leg)
                _add(local / "Programs" / leg)
        else:
            parent = standard_data_dir().parent
            for leg in LEGACY_APP_IDS:
                _add(parent / leg)
    return candidates


def _read_json_safe(path: Path):
    try:
        if path.is_file() and path.stat().st_size > 0:
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return None


def _write_json_atomic(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def merge_long_term_memory(dst_data: dict, src_data: dict) -> dict:
    """Merge two `long_term.json` dicts without losing facts or session summaries."""
    out: dict = {}
    if isinstance(dst_data, dict):
        for k, v in dst_data.items():
            if isinstance(v, dict):
                out[k] = dict(v)
            elif isinstance(v, list):
                out[k] = list(v)
            else:
                out[k] = v

    if not isinstance(src_data, dict):
        return out

    for cat in ("identity", "preferences", "projects", "relationships", "wishes", "notes"):
        out.setdefault(cat, {})

    for cat, entries in src_data.items():
        if cat == "sessions":
            continue
        if isinstance(entries, dict):
            target_cat = out.get(cat)
            if not isinstance(target_cat, dict):
                target_cat = {}
                out[cat] = target_cat
            for key, entry in entries.items():
                if not isinstance(entry, dict):
                    if key not in target_cat:
                        target_cat[key] = entry
                    continue
                cur = target_cat.get(key)
                if not isinstance(cur, dict):
                    target_cat[key] = dict(entry)
                    continue
                cur_val = str(cur.get("value") or "").strip()
                new_val = str(entry.get("value") or "").strip()
                cur_ts = str(cur.get("updated") or "")
                new_ts = str(entry.get("updated") or "")
                if (not cur_val and new_val) or (new_val and new_ts > cur_ts):
                    target_cat[key] = dict(entry)
        elif cat not in out:
            out[cat] = entries

    # Merge & deduplicate sessions chronologically, capped at last 50
    merged_sessions: list[dict] = []
    seen_sessions: set[tuple[str, str]] = set()
    raw_lists = []
    if isinstance(src_data.get("sessions"), list):
        raw_lists.append(src_data["sessions"])
    if isinstance(out.get("sessions"), list):
        raw_lists.append(out["sessions"])
    for sess_list in raw_lists:
        for item in sess_list:
            if not isinstance(item, dict):
                continue
            dt = str(item.get("date") or "")
            sm = str(item.get("summary") or "").strip()
            sig = (dt, sm)
            if sm and sig not in seen_sessions:
                seen_sessions.add(sig)
                merged_sessions.append(dict(item))
    merged_sessions.sort(key=lambda s: str(s.get("date") or ""))
    out["sessions"] = merged_sessions[-50:]
    return out


def merge_api_keys(dst_data: dict, src_data: dict) -> dict:
    """Merge config dicts: preserve existing non-empty target keys, backfill missing ones."""
    out = dict(dst_data) if isinstance(dst_data, dict) else {}
    if not isinstance(src_data, dict):
        return out
    for k, v in src_data.items():
        if k not in out or out[k] in ("", None, {}, []):
            out[k] = v
        elif isinstance(out[k], dict) and isinstance(v, dict):
            nested = dict(out[k])
            for nk, nv in v.items():
                if nk not in nested or nested[nk] in ("", None, {}, []):
                    nested[nk] = nv
                elif isinstance(nested[nk], dict) and isinstance(nv, dict):
                    sub = dict(nested[nk])
                    for sk, sv in nv.items():
                        if sk not in sub or sub[sk] in ("", None):
                            sub[sk] = sv
                    nested[nk] = sub
            out[k] = nested
    return out


def _copy_missing_tree(src_dir: Path, dst_dir: Path) -> int:
    if not src_dir.is_dir():
        return 0
    copied = 0
    for item in src_dir.rglob("*"):
        if item.is_dir():
            continue
        rel = item.relative_to(src_dir)
        dst = dst_dir / rel
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dst)
            copied += 1
    return copied


def _is_meaningful_plugin_payload(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size == 0:
        return False
    if path.suffix.lower() != ".json":
        return True
    data_obj = _read_json_safe(path)
    if isinstance(data_obj, list):
        return len(data_obj) > 0
    if isinstance(data_obj, dict):
        # Empty templates like learning_state {"active": False, "book_name": "", "selection": "", "pending": False}
        if set(data_obj.keys()) <= {"active", "book_name", "selection", "pending"}:
            return bool(data_obj.get("book_name") or data_obj.get("selection") or data_obj.get("active"))
        return bool(data_obj)
    return bool(data_obj)


def migrate_legacy_data(
    sources: Optional[Iterable[Path]] = None,
    include_system: Optional[bool] = None,
    force: bool = False,
) -> dict:
    """
    Copy/merge user data from prior portable or older installer folders into
    `data_dir()` without deleting or breaking old sources.

    Returns a summary dict: {"target": str, "sources_checked": [...], "migrated": [...]}
    """
    target = data_dir()
    target_key = _norm_key(target)
    with _MIGRATE_LOCK:
        ensure_data_dirs()
        manifest_path = target / ".migration_manifest.json"
        manifest = _read_json_safe(manifest_path)
        if not isinstance(manifest, dict):
            manifest = {"version": 1, "sources": {}}

        if include_system is None:
            include_system = not bool(os.environ.get("SHAVIS_DATA_DIR", "").strip())

        cand_list = (
            [Path(s) for s in sources if _norm_key(Path(s)) != target_key]
            if sources is not None
            else legacy_candidate_dirs(include_system=include_system)
        )

        migrated_items: list[str] = []
        sources_checked: list[str] = []
        src_records: dict = manifest.setdefault("sources", {})

        for src_root in cand_list:
            if not src_root.is_dir():
                continue
            s_key = _norm_key(src_root)
            sources_checked.append(str(src_root))

            # Collect tracked mtimes for fast incremental re-check
            watch_files = [
                src_root / "memory" / "long_term.json",
                src_root / "config" / "api_keys.json",
                src_root / "memory" / "routines.json",
                *[src_root / "plugins" / fn for fn in _PLUGIN_DATA_FILES],
                *[src_root / "plugins_data" / fn for fn in _PLUGIN_DATA_FILES],
            ]
            sig_parts = []
            for wf in watch_files:
                try:
                    if wf.is_file():
                        st = wf.stat()
                        sig_parts.append(f"{wf.name}:{int(st.st_mtime)}:{st.st_size}")
                except Exception:
                    pass
            for sub in ("config/certs", "memory/tasks", "skills/custom", "config/project_briefs"):
                sp = src_root / sub
                if sp.is_dir():
                    try:
                        sig_parts.append(f"{sub}:{sum(1 for _ in sp.rglob('*'))}")
                    except Exception:
                        pass
            sig = "|".join(sig_parts)
            if not sig:
                continue
            if not force and src_records.get(s_key, {}).get("sig") == sig:
                continue

            # 1) long_term.json (merge intelligently)
            src_mem = _read_json_safe(src_root / "memory" / "long_term.json")
            if isinstance(src_mem, dict):
                dst_mem_path = long_term_memory_file()
                dst_mem = _read_json_safe(dst_mem_path) or {}
                merged_mem = merge_long_term_memory(dst_mem, src_mem)
                if merged_mem != dst_mem:
                    _write_json_atomic(dst_mem_path, merged_mem)
                    migrated_items.append(f"long_term.json <- {src_root}")

            # 2) api_keys.json (merge keys, preserve newer valid keys)
            src_cfg = _read_json_safe(src_root / "config" / "api_keys.json")
            if isinstance(src_cfg, dict) and src_cfg:
                dst_cfg_path = api_keys_file()
                dst_cfg = _read_json_safe(dst_cfg_path) or {}
                merged_cfg = merge_api_keys(dst_cfg, src_cfg)
                if merged_cfg != dst_cfg:
                    _write_json_atomic(dst_cfg_path, merged_cfg)
                    migrated_items.append(f"api_keys.json <- {src_root}")

            # 3) routines.json
            src_rt = _read_json_safe(src_root / "memory" / "routines.json")
            if isinstance(src_rt, dict) and src_rt:
                dst_rt_path = routines_file()
                if not dst_rt_path.exists():
                    _write_json_atomic(dst_rt_path, src_rt)
                    migrated_items.append(f"routines.json <- {src_root}")

            # 4) Directory trees (certs, tasks, reports, custom skills, briefs)
            for rel_src, dst_dir_fn in (
                ("config/certs", certs_dir),
                ("memory/tasks", tasks_dir),
                ("reports", reports_dir),
                ("config/project_briefs", project_briefs_dir),
                ("skills/custom", custom_skills_dir),
            ):
                n = _copy_missing_tree(src_root / rel_src, dst_dir_fn())
                if n > 0:
                    migrated_items.append(f"{rel_src} ({n} file(s)) <- {src_root}")

            # 5) Plugin state files (plugins_data/ takes priority over plugins/)
            for fn in _PLUGIN_DATA_FILES:
                dst_p = plugin_data(fn)
                if _is_meaningful_plugin_payload(dst_p):
                    continue
                for cand_rel in ("plugins_data", "plugins"):
                    src_p = src_root / cand_rel / fn
                    if _is_meaningful_plugin_payload(src_p):
                        dst_p.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src_p, dst_p)
                        migrated_items.append(f"{fn} <- {src_p.parent}")
                        break

            src_records[s_key] = {"sig": sig, "migrated_at": time.strftime("%Y-%m-%d %H:%M:%S")}

        if migrated_items or not manifest_path.exists():
            manifest["data_dir"] = str(target)
            _write_json_atomic(manifest_path, manifest)

        _MIGRATED_ROOTS.add(target_key)
        return {
            "target": str(target),
            "sources_checked": sources_checked,
            "migrated": migrated_items,
        }


def ensure_migrated() -> None:
    """Fast idempotent guard called once per data_dir() during startup/module load."""
    key = _norm_key(data_dir())
    if key in _MIGRATED_ROOTS:
        return
    try:
        migrate_legacy_data()
    except Exception:
        pass


def pip_install_argv(*packages: str) -> list[str] | None:
    """argv that installs packages for this program, or None in a frozen build."""
    if is_compiled():
        return None
    return [sys.executable, "-m", "pip", "install", *packages]


def missing_hint(package: str) -> str:
    """One sentence on how to get a missing package."""
    if is_compiled():
        return f"This version of the app does not include '{package}'."
    return f"Install it with: pip install {package}"


def user_python() -> str | None:
    """A Python for running the user's own code: this one from source, else
    whatever is on PATH (never the Microsoft Store placeholder)."""
    if not is_compiled():
        return sys.executable
    for name in ("python", "python3", "py"):
        found = shutil.which(name)
        if found and "WindowsApps" not in found:
            return found
    return None

