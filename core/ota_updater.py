"""
SHAVIS OTA Self-Updater — supports Installed (setup.exe), Portable (.zip), and Source (.git) modes.

Checks the configured GitHub repository (`git remote.origin.url` -> `releases/latest` -> `git ls-remote`
fallback), respects "Skip this version" and "Never ask automatically" preferences, validates downloaded
artifacts before replacing files, and preserves user keys/memory/custom skills cleanly.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

APP_VERSION = "2.2.4-si"
DEFAULT_REPO_URL = "https://github.com/shazeb-s-a-k/SHAVIS.git"
DEFAULT_API_BASE = "https://api.github.com"

_OS = platform.system()
_WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if _OS == "Windows" else {}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def parse_version(tag: str) -> tuple[tuple[int, ...], int, str]:
    """Convert 'v2.1.1-si' or '2.0.0-beta' into a sortable tuple."""
    s = (tag or "").strip()
    if s.lower().startswith("v"):
        s = s[1:]
    main_part, _, suffix = s.partition("-")
    nums: list[int] = []
    for tok in re.split(r"[._]+", main_part):
        m = re.match(r"^(\d+)", tok)
        if m:
            nums.append(int(m.group(1)))
    if not nums:
        nums = [0]
    while len(nums) < 3:
        nums.append(0)
    suf = suffix.lower().strip()
    is_pre = any(k in suf for k in ("alpha", "beta", "rc", "dev", "preview"))
    return (tuple(nums), 0 if is_pre else 1, suf)


def is_newer_version(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def normalize_version(tag: str) -> str:
    s = (tag or "").strip()
    return s[1:] if s.lower().startswith("v") else s


def get_current_version(base_dir: Optional[Path] = None) -> str:
    """Return the higher of bundled APP_VERSION and local version.json."""
    b = base_dir or _base_dir()
    best = APP_VERSION
    vf = b / "version.json"
    if vf.is_file():
        try:
            data = json.loads(vf.read_text(encoding="utf-8"))
            vfile = normalize_version(str(data.get("version") or ""))
            if vfile and is_newer_version(vfile, best):
                best = vfile
        except Exception:
            pass
    return best


def get_repo_url(base_dir: Optional[Path] = None) -> str:
    """Resolve the repository git URL from local git remote or config, else default."""
    b = base_dir or _base_dir()
    try:
        from memory.config_manager import load_api_keys
        custom = (load_api_keys().get("ota_repo_url") or "").strip()
        if custom:
            return custom
    except Exception:
        pass
    if (b / ".git").exists():
        try:
            r = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"],
                cwd=str(b),
                capture_output=True,
                text=True,
                timeout=4,
                **_WIN_HIDE,
            )
            u = (r.stdout or "").strip()
            if u:
                return u
        except Exception:
            pass
    return DEFAULT_REPO_URL


def parse_github_owner_repo(repo_url: str) -> tuple[str, str]:
    """Extract (owner, repo) from HTTPS or SSH GitHub git URLs."""
    u = (repo_url or DEFAULT_REPO_URL).strip()
    m = re.search(r"github\.com[:/]([^/]+)/([^/#?\s]+?)(?:\.git)?/?$", u, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2)
    return "shazeb-s-a-k", "SHAVIS"


def detect_install_mode(base_dir: Optional[Path] = None) -> str:
    """Return 'installed', 'portable', or 'source'."""
    if base_dir is None and not getattr(sys, "frozen", False):
        return "source"
    b = base_dir or _base_dir()
    if (b / "main.py").is_file() and (b / ".git").exists() and not (b / "uninstall.exe").is_file():
        return "source"
    if (b / "uninstall.exe").is_file():
        return "installed"
    if _OS == "Windows":
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall\SHAVIS",
            ) as k:
                loc, _ = winreg.QueryValueEx(k, "InstallLocation")
                if loc and Path(loc).resolve() == b.resolve():
                    return "installed"
        except Exception:
            pass
    return "portable" if (getattr(sys, "frozen", False) or (b / "SHAVIS.exe").is_file()) else "source"


def _fetch_latest_release_json(owner: str, repo: str, api_base: str, repo_url: str) -> dict:
    """Fetch latest non-draft GitHub release metadata with web-redirect & git fallback."""
    import requests

    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "SHAVIS-OTA-Updater/2.1",
    }
    base = api_base.rstrip("/")
    rel_data: Optional[dict] = None

    for ep in (
        f"{base}/repos/{owner}/{repo}/releases/latest",
        f"{base}/repos/{owner}/{repo}/releases?per_page=8",
    ):
        try:
            r = requests.get(ep, headers=headers, timeout=10)
            if r.status_code == 200:
                payload = r.json()
                if isinstance(payload, dict) and payload.get("tag_name"):
                    rel_data = payload
                    break
                if isinstance(payload, list):
                    valid = [x for x in payload if isinstance(x, dict) and not x.get("draft") and x.get("tag_name")]
                    if valid:
                        valid.sort(key=lambda x: parse_version(x["tag_name"]), reverse=True)
                        rel_data = valid[0]
                        break
        except Exception:
            pass

    if rel_data is not None:
        return rel_data

    # Fallback 1: GitHub web redirect (works even under strict REST API rate limits)
    if base == DEFAULT_API_BASE:
        try:
            r_web = requests.get(
                f"https://github.com/{owner}/{repo}/releases/latest",
                allow_redirects=False,
                headers={"User-Agent": "SHAVIS-OTA-Updater/2.1"},
                timeout=10,
            )
            loc = r_web.headers.get("Location", "")
            m = re.search(r"/releases/tag/([^/?#\s]+)", loc)
            if m:
                tag = m.group(1)
                return {
                    "tag_name": tag,
                    "name": f"SHAVIS {tag}",
                    "body": "Release available on GitHub.",
                    "html_url": f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
                    "zipball_url": f"https://github.com/{owner}/{repo}/archive/refs/tags/{tag}.zip",
                    "assets": [
                        {
                            "name": "SHAVIS-Setup-x64.exe",
                            "browser_download_url": f"https://github.com/{owner}/{repo}/releases/download/{tag}/SHAVIS-Setup-x64.exe",
                            "size": 0,
                        },
                        {
                            "name": "SHAVIS-Windows-x64.zip",
                            "browser_download_url": f"https://github.com/{owner}/{repo}/releases/download/{tag}/SHAVIS-Windows-x64.zip",
                            "size": 0,
                        },
                    ],
                }
        except Exception:
            pass

        # Fallback 2: git ls-remote --tags directly against repo git URL
        try:
            gr = subprocess.run(
                ["git", "ls-remote", "--tags", repo_url],
                capture_output=True,
                text=True,
                timeout=10,
                **_WIN_HIDE,
            )
            if gr.returncode == 0 and gr.stdout:
                tags: list[str] = []
                for line in gr.stdout.splitlines():
                    if "refs/tags/" in line and not line.endswith("^{}"):
                        tags.append(line.split("refs/tags/", 1)[1].strip())
                if tags:
                    tags.sort(key=parse_version, reverse=True)
                    tag = tags[0]
                    return {
                        "tag_name": tag,
                        "name": f"SHAVIS {tag}",
                        "body": f"Tag {tag} published in git repository.",
                        "html_url": f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
                        "zipball_url": f"https://github.com/{owner}/{repo}/archive/refs/tags/{tag}.zip",
                        "assets": [
                            {
                                "name": "SHAVIS-Setup-x64.exe",
                                "browser_download_url": f"https://github.com/{owner}/{repo}/releases/download/{tag}/SHAVIS-Setup-x64.exe",
                                "size": 0,
                            },
                            {
                                "name": "SHAVIS-Windows-x64.zip",
                                "browser_download_url": f"https://github.com/{owner}/{repo}/releases/download/{tag}/SHAVIS-Windows-x64.zip",
                                "size": 0,
                            },
                        ],
                    }
        except Exception:
            pass

    raise RuntimeError("Could not reach repository release endpoint.")


def check_for_update(
    manual: bool = False,
    api_base: Optional[str] = None,
    repo_url: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> dict:
    """Check GitHub Releases / git remote for a newer SHAVIS version."""
    from memory.config_manager import (
        get_ota_enabled,
        get_ota_skipped_version,
    )

    cur_ver = get_current_version(base_dir)
    mode = detect_install_mode(base_dir)
    r_url = repo_url or get_repo_url(base_dir)
    owner, repo = parse_github_owner_repo(r_url)

    if not manual and not get_ota_enabled():
        return {
            "update_available": False,
            "current_version": cur_ver,
            "latest_version": cur_ver,
            "mode": mode,
            "repo_url": r_url,
            "reason": "disabled",
        }

    try:
        rel = _fetch_latest_release_json(
            owner, repo, api_base or DEFAULT_API_BASE, r_url
        )
    except Exception as e:
        return {
            "update_available": False,
            "current_version": cur_ver,
            "latest_version": cur_ver,
            "mode": mode,
            "repo_url": r_url,
            "error": str(e),
            "reason": "error",
        }

    raw_tag = str(rel.get("tag_name") or "").strip()
    latest_ver = normalize_version(raw_tag)
    if not latest_ver or not is_newer_version(latest_ver, cur_ver):
        return {
            "update_available": False,
            "current_version": cur_ver,
            "latest_version": latest_ver or cur_ver,
            "tag_name": raw_tag,
            "mode": mode,
            "repo_url": r_url,
            "reason": "up_to_date",
        }

    skipped = normalize_version(get_ota_skipped_version())
    if not manual and skipped and parse_version(latest_ver) == parse_version(skipped):
        return {
            "update_available": False,
            "current_version": cur_ver,
            "latest_version": latest_ver,
            "tag_name": raw_tag,
            "mode": mode,
            "repo_url": r_url,
            "reason": "skipped",
        }

    assets = {a.get("name", ""): a for a in (rel.get("assets") or []) if isinstance(a, dict)}
    setup_asset = assets.get("SHAVIS-Setup-x64.exe")
    zip_asset = assets.get("SHAVIS-Windows-x64.zip")

    chosen = None
    if mode == "installed":
        chosen = setup_asset or zip_asset
    elif mode == "portable":
        chosen = zip_asset or setup_asset

    return {
        "update_available": True,
        "current_version": cur_ver,
        "latest_version": latest_ver,
        "tag_name": raw_tag,
        "release_name": str(rel.get("name") or f"SHAVIS {raw_tag}"),
        "release_notes": str(rel.get("body") or "Bug fixes, reliability & Skill Store enhancements."),
        "html_url": str(rel.get("html_url") or f"https://github.com/{owner}/{repo}/releases/tag/{raw_tag}"),
        "mode": mode,
        "repo_url": r_url,
        "asset_name": chosen.get("name", "") if chosen else "",
        "asset_url": chosen.get("browser_download_url", "") if chosen else "",
        "asset_size": int(chosen.get("size") or 0) if chosen else 0,
        "zipball_url": str(rel.get("zipball_url") or ""),
        "reason": "available",
    }


def _download_file(
    url: str,
    dest: Path,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> Path:
    import requests

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(
        url,
        stream=True,
        timeout=30,
        headers={"User-Agent": "SHAVIS-OTA-Updater/2.1"},
    ) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=131072):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total, f"Downloading {dest.name}...")
    tmp.replace(dest)
    return dest


def _write_version_manifest(target_dir: Path, version_str: str, repo_url: str) -> None:
    try:
        (target_dir / "version.json").write_text(
            json.dumps({"version": normalize_version(version_str), "repo": repo_url}, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def _strip_staging_user_data(staging: Path) -> None:
    """Never let extracted archives overwrite user keys, certs, memories, or custom skills."""
    for rel in (
        "config/api_keys.json",
        "config/certs",
        "memory/long_term.json",
        "skills/custom",
    ):
        p = staging / rel
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file():
            try:
                p.unlink()
            except Exception:
                pass


def download_and_apply_update(
    info: dict,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    pid: Optional[int] = None,
    base_dir: Optional[Path] = None,
    mode_override: Optional[str] = None,
    no_launch: bool = False,
) -> dict:
    """Download the appropriate update artifact and schedule/apply replacement."""
    mode = mode_override or info.get("mode") or detect_install_mode(base_dir)
    target_dir = Path(base_dir or _base_dir()).resolve()
    latest = normalize_version(info.get("latest_version") or info.get("tag_name") or "")
    repo_url = info.get("repo_url") or get_repo_url(target_dir)
    proc_pid = pid if pid is not None else os.getpid()

    if mode == "source":
        if progress_cb:
            progress_cb(10, 100, "Checking git working tree...")
        st = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(target_dir),
            capture_output=True,
            text=True,
            timeout=10,
            **_WIN_HIDE,
        )
        if st.returncode == 0 and (st.stdout or "").strip():
            return {
                "ok": False,
                "restart_needed": False,
                "message": "Local uncommitted changes detected in source folder. Commit or stash changes before running source OTA pull.",
            }
        if progress_cb:
            progress_cb(45, 100, "Pulling latest updates from GitHub...")
        pl = subprocess.run(
            ["git", "pull", "--ff-only", "origin", "main"],
            cwd=str(target_dir),
            capture_output=True,
            text=True,
            timeout=120,
            **_WIN_HIDE,
        )
        if pl.returncode != 0:
            err = (pl.stderr or pl.stdout or "").strip()[:220]
            return {"ok": False, "restart_needed": False, "message": f"git pull failed: {err}"}
        if latest:
            _write_version_manifest(target_dir, latest, repo_url)
        if progress_cb:
            progress_cb(100, 100, "Source updated cleanly.")
        return {
            "ok": True,
            "restart_needed": False,
            "message": f"Updated source repository to v{latest or 'latest'}. Restart SHAVIS to run the new version.",
        }

    asset_url = (info.get("asset_url") or "").strip()
    asset_name = (info.get("asset_name") or "").strip()
    if not asset_url:
        return {
            "ok": False,
            "restart_needed": False,
            "message": "No downloadable Windows binary asset found in release.",
        }

    ota_dir = Path(tempfile.gettempdir()) / "shavis_ota"
    if ota_dir.exists():
        shutil.rmtree(ota_dir, ignore_errors=True)
    ota_dir.mkdir(parents=True, exist_ok=True)

    dl_path = ota_dir / (asset_name or ("SHAVIS-Setup-x64.exe" if asset_name.endswith(".exe") else "SHAVIS-Windows-x64.zip"))
    _download_file(asset_url, dl_path, progress_cb=progress_cb)

    cmd_script = ota_dir / "apply_ota.cmd"

    if dl_path.suffix.lower() == ".exe":
        hdr = dl_path.read_bytes()[:2]
        if hdr != b"MZ":
            return {"ok": False, "restart_needed": False, "message": "Downloaded setup.exe failed PE header check."}
        if progress_cb:
            progress_cb(100, 100, "Launching silent installer upgrade...")
        launch_flag = "" if no_launch else " --launch"
        ver_json = json.dumps({"version": latest, "repo": repo_url})
        lines = [
            "@echo off",
            "setlocal",
            f"set PID={proc_pid}",
            ":waitloop",
            'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL',
            "if not errorlevel 1 (",
            "  ping -n 2 127.0.0.1 >NUL",
            "  goto waitloop",
            ")",
            "ping -n 2 127.0.0.1 >NUL",
            f'"{dl_path}" --silent --dir="{target_dir}" --no-desktop --no-startmenu{launch_flag}',
            f'> "{target_dir}\\version.json" echo {ver_json}',
            "endlocal",
        ]
        cmd_script.write_text("\r\n".join(lines), encoding="utf-8")
        subprocess.Popen(
            ["cmd.exe", "/c", str(cmd_script)],
            cwd=str(ota_dir),
            **_WIN_HIDE,
        )
        return {
            "ok": True,
            "restart_needed": True,
            "script": str(cmd_script),
            "message": f"Installing SHAVIS v{latest} via Setup...",
        }

    # Portable ZIP upgrade
    if progress_cb:
        progress_cb(92, 100, "Verifying & unpacking portable update...")
    staging = ota_dir / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dl_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            return {"ok": False, "restart_needed": False, "message": f"Corrupt archive entry: {bad}"}
        zf.extractall(staging)

    # Unwrap top-level SHAVIS/ directory if packaged as SHAVIS/...
    payload_root = staging / "SHAVIS" if (staging / "SHAVIS" / "SHAVIS.exe").is_file() else staging
    if not (payload_root / "SHAVIS.exe").is_file():
        return {"ok": False, "restart_needed": False, "message": "Update ZIP does not contain SHAVIS.exe."}

    _strip_staging_user_data(payload_root)
    if latest:
        _write_version_manifest(payload_root, latest, repo_url)

    if progress_cb:
        progress_cb(100, 100, "Applying portable update & restarting...")

    lines = [
        "@echo off",
        "setlocal",
        f"set PID={proc_pid}",
        ":waitloop",
        'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL',
        "if not errorlevel 1 (",
        "  ping -n 2 127.0.0.1 >NUL",
        "  goto waitloop",
        ")",
        "ping -n 2 127.0.0.1 >NUL",
        f'xcopy /E /Y /I /Q "{payload_root}\\*" "{target_dir}\\" >NUL',
    ]
    if not no_launch:
        lines.append(f'start "" "{target_dir}\\SHAVIS.exe"')
    lines.append("endlocal")
    cmd_script.write_text("\r\n".join(lines), encoding="utf-8")

    subprocess.Popen(
        ["cmd.exe", "/c", str(cmd_script)],
        cwd=str(ota_dir),
        **_WIN_HIDE,
    )
    return {
        "ok": True,
        "restart_needed": True,
        "script": str(cmd_script),
        "message": f"Portable update v{latest} staged — restarting SHAVIS...",
    }
