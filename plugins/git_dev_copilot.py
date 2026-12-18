"""
OpenCode / Claude Code-Style Local Repository Copilot Plugin for SHAVIS.
Analyzes any local project directory: file/language breakdown, git status/commits,
symbol/text search, and TODO/FIXME audit.
"""
from __future__ import annotations

import collections
import os
import subprocess
from pathlib import Path

PLUGIN = {
    "name": "git_dev_copilot",
    "description": (
        "Inspects any local software project or git repository: summarizes files/languages, "
        "shows git status and recent commits, searches code symbols, or scans TODO/FIXMEs. "
        "Actions: 'repo_overview', 'git_status', 'recent_commits', 'search_code', 'find_todos'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'repo_overview', 'git_status', 'recent_commits', 'search_code', or 'find_todos'",
            },
            "repo_path": {
                "type": "STRING",
                "description": "Path to the project directory (defaults to current workspace)",
            },
            "query": {
                "type": "STRING",
                "description": "Search keyword/symbol (for 'search_code')",
            },
        },
        "required": ["action"],
    },
}

_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", ".next"}


def _git(repo: Path, args: list[str]) -> str:
    try:
        p = subprocess.run(["git"] + args, cwd=str(repo), capture_output=True, text=True, timeout=8)
        return (p.stdout or p.stderr or "").strip()
    except Exception as e:
        return f"git unavailable: {e}"


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "repo_overview").strip().lower()
    repo_raw = (parameters.get("repo_path") or "").strip()
    repo = Path(repo_raw).expanduser() if repo_raw else Path.cwd()
    if not repo.is_dir():
        return f"Directory not found: {repo}"

    if action == "git_status":
        out = _git(repo, ["status", "--short", "--branch"]) or "Clean working tree."
        if player and hasattr(player, "show_content"):
            player.show_content(f"GIT STATUS · {repo.name}", out[:3500])
        return out[:3500]

    if action == "recent_commits":
        out = _git(repo, ["log", "-n", "12", "--oneline", "--decorate"]) or "No git history."
        if player and hasattr(player, "show_content"):
            player.show_content(f"GIT LOG · {repo.name}", out[:3500])
        return out[:3500]

    if action == "search_code":
        q = (parameters.get("query") or "").strip()
        if not q:
            return "Specify a keyword or symbol to search."
        hits = []
        ql = q.lower()
        for root, dirs, files in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            for fn in files:
                if fn.endswith((".py", ".js", ".ts", ".tsx", ".rs", ".go", ".java", ".cpp", ".c", ".html", ".css", ".md", ".json")):
                    fp = Path(root) / fn
                    try:
                        for i, ln in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                            if ql in ln.lower():
                                hits.append(f"{fp.relative_to(repo)}:{i}: {ln.strip()[:100]}")
                                if len(hits) >= 25:
                                    break
                    except Exception:
                        pass
            if len(hits) >= 25:
                break
        out = "\n".join(hits) if hits else f"No code matches for '{q}' in {repo.name}."
        if player and hasattr(player, "show_content"):
            player.show_content(f"CODE SEARCH · {q}", out)
        return out

    if action == "find_todos":
        hits = []
        for root, dirs, files in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            for fn in files:
                if fn.endswith((".py", ".js", ".ts", ".tsx", ".rs", ".go", ".java", ".cpp")):
                    fp = Path(root) / fn
                    try:
                        for i, ln in enumerate(fp.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                            if "TODO" in ln or "FIXME" in ln:
                                hits.append(f"{fp.relative_to(repo)}:{i}: {ln.strip()[:100]}")
                                if len(hits) >= 25:
                                    break
                    except Exception:
                        pass
            if len(hits) >= 25:
                break
        out = "\n".join(hits) if hits else f"No TODO/FIXME comments found in {repo.name}."
        if player and hasattr(player, "show_content"):
            player.show_content(f"TODOS · {repo.name}", out)
        return out

    # Default: repo_overview
    exts = collections.Counter()
    total_files = 0
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        for fn in files:
            total_files += 1
            exts[Path(fn).suffix.lower() or "(none)"] += 1
    top_exts = ", ".join(f"{e}: {c}" for e, c in exts.most_common(8))
    git_br = _git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    out = (
        f"REPO OVERVIEW: {repo}\n"
        f"Total Files: {total_files} | Git Branch: {git_br}\n"
        f"Top File Types: {top_exts}"
    )
    if player and hasattr(player, "show_content"):
        player.show_content(f"REPO · {repo.name}", out)
    return out
