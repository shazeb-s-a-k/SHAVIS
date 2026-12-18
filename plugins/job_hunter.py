"""
Autonomous Job Hunter & Career Tracker Plugin for SHAVIS.
Searches live job boards (Remotive, Arbeitnow, RemoteOK, DuckDuckGo) by role/location,
tracks saved applications, and drafts tailored cover letters.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import requests

SAVED_FILE = Path(__file__).resolve().parent / "jobs_saved.json"

PLUGIN = {
    "name": "job_hunter",
    "description": (
        "Searches live job listings (remote & local boards including Remotive, Arbeitnow, RemoteOK, "
        "LinkedIn/Indeed/Naukri search), tracks saved job applications, and generates tailored cover-letter drafts. "
        "Actions: 'search', 'save', 'list_saved', 'update_status', 'cover_letter'. "
        "Trigger when user asks to find jobs, internships, remote roles, or help applying for a job."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'search', 'save', 'list_saved', 'update_status', or 'cover_letter'",
            },
            "query": {
                "type": "STRING",
                "description": "Job title or skills, e.g. 'python developer', 'data analyst', 'ui designer'",
            },
            "location": {
                "type": "STRING",
                "description": "City, country, or 'remote' (optional, default 'remote')",
            },
            "company": {
                "type": "STRING",
                "description": "Company name (for 'save', 'update_status', or 'cover_letter')",
            },
            "url": {
                "type": "STRING",
                "description": "Apply URL (optional, for 'save')",
            },
            "status": {
                "type": "STRING",
                "description": "Application status: 'saved', 'applied', 'interview', 'offer', 'rejected'",
            },
        },
        "required": ["action"],
    },
    "behavior": "NON_BLOCKING",
}


def _load_saved() -> list[dict]:
    if not SAVED_FILE.exists():
        return []
    try:
        d = json.loads(SAVED_FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except Exception:
        return []


def _save_jobs(items: list[dict]) -> None:
    SAVED_FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def _search_remotive(query: str, limit: int = 8) -> list[dict]:
    out = []
    try:
        r = requests.get(
            "https://remotive.com/api/remote-jobs",
            params={"search": query, "limit": limit},
            timeout=10,
            headers={"User-Agent": "SHAVIS-JobHunter/1.0"},
        )
        if r.status_code == 200:
            for j in r.json().get("jobs", [])[:limit]:
                out.append({
                    "title": j.get("title", ""),
                    "company": j.get("company_name", ""),
                    "location": j.get("candidate_required_location", "Remote"),
                    "salary": j.get("salary", "") or "Not listed",
                    "url": j.get("url", ""),
                    "source": "Remotive",
                })
    except Exception:
        pass
    return out


def _search_arbeitnow(query: str, location: str, limit: int = 6) -> list[dict]:
    out = []
    q_words = [w for w in query.lower().split() if len(w) > 2]
    loc_lc = location.lower().strip()
    try:
        r = requests.get("https://www.arbeitnow.com/api/job-board-api", timeout=10,
                         headers={"User-Agent": "SHAVIS-JobHunter/1.0"})
        if r.status_code == 200:
            for j in r.json().get("data", []):
                blob = f"{j.get('title', '')} {j.get('description', '')} {' '.join(j.get('tags', []))}".lower()
                loc_j = str(j.get("location", "")).lower()
                if q_words and not all(w in blob for w in q_words[:2]):
                    continue
                if loc_lc and loc_lc not in ("remote", "any") and loc_lc not in loc_j and not j.get("remote"):
                    continue
                out.append({
                    "title": j.get("title", ""),
                    "company": j.get("company_name", ""),
                    "location": "Remote" if j.get("remote") else j.get("location", ""),
                    "salary": "Not listed",
                    "url": j.get("url", ""),
                    "source": "Arbeitnow",
                })
                if len(out) >= limit:
                    break
    except Exception:
        pass
    return out


def _search_ddg_jobs(query: str, location: str, limit: int = 8) -> list[dict]:
    out = []
    try:
        from ddgs import DDGS
        q = f"{query} jobs {location}".strip()
        with DDGS() as ddgs:
            for r in ddgs.text(q, max_results=limit):
                title = (r.get("title") or "").strip()
                href = (r.get("href") or "").strip()
                body = (r.get("body") or "").strip()
                if title and href:
                    out.append({
                        "title": title[:90],
                        "company": re.sub(r"^https?://(www\.)?", "", href).split("/")[0],
                        "location": location or "Web",
                        "salary": "",
                        "url": href,
                        "snippet": body[:140],
                        "source": "Web Search",
                    })
    except Exception:
        pass
    return out


def run(parameters: dict, player=None, session_memory=None) -> str:
    action = (parameters.get("action") or "search").strip().lower()
    query = (parameters.get("query") or "").strip()
    location = (parameters.get("location") or "remote").strip()
    company = (parameters.get("company") or "").strip()
    url = (parameters.get("url") or "").strip()
    status = (parameters.get("status") or "saved").strip().lower()

    if action == "save":
        if not query and not company:
            return "Specify the job title or company to save."
        saved = _load_saved()
        saved.insert(0, {
            "id": int(time.time() * 1000),
            "title": query or "Role",
            "company": company or "Unknown",
            "location": location,
            "url": url,
            "status": status,
            "saved_at": time.strftime("%Y-%m-%d %H:%M"),
        })
        _save_jobs(saved)
        msg = f"Saved job '{query}' at {company or 'Unknown'} [{status.upper()}]."
        if player:
            player.write_log(f"JOBS: {msg}")
        return msg

    if action == "update_status":
        saved = _load_saved()
        q = (company or query).lower()
        for item in saved:
            if q and (q in item.get("company", "").lower() or q in item.get("title", "").lower()):
                item["status"] = status
                _save_jobs(saved)
                return f"Updated '{item['title']}' at {item['company']} to [{status.upper()}]."
        return f"No saved job matched '{company or query}'."

    if action == "list_saved":
        saved = _load_saved()
        if not saved:
            return "No saved job applications yet."
        lines = [f"Saved Jobs ({len(saved)}):"]
        for i, j in enumerate(saved[:15], 1):
            lines.append(f"{i}. [{j.get('status', 'saved').upper()}] {j.get('title')} @ {j.get('company')} ({j.get('location')})")
        out = "\n".join(lines)
        if player and hasattr(player, "show_content"):
            player.show_content("SAVED JOB APPLICATIONS", out)
        return out

    if action == "cover_letter":
        role = query or "this position"
        comp = company or "your team"
        draft = (
            f"Dear Hiring Team at {comp},\n\n"
            f"I am excited to apply for the {role} role. With hands-on experience delivering "
            f"reliable solutions, fast iteration, and measurable impact, I am confident I can "
            f"contribute immediately to {comp}'s goals.\n\n"
            f"Highlights I bring:\n"
            f"• End-to-end ownership from design to production\n"
            f"• Strong problem-solving and clear cross-team communication\n"
            f"• Proven adaptability in fast-moving environments\n\n"
            f"Thank you for your time and consideration.\nBest regards"
        )
        if player and hasattr(player, "show_content"):
            player.show_content(f"COVER LETTER · {comp}", draft)
        return draft

    # Default: live job search
    if not query:
        return "Tell me what job title or skill you want me to search for (e.g. 'Python developer')."

    results: list[dict] = []
    if location.lower() in ("remote", "anywhere", "worldwide", ""):
        results.extend(_search_remotive(query, limit=6))
    results.extend(_search_arbeitnow(query, location, limit=5))
    if len(results) < 6:
        results.extend(_search_ddg_jobs(query, location, limit=6))

    # Deduplicate by URL/title
    seen = set()
    unique = []
    for r in results:
        key = (r.get("url") or r.get("title", "")).lower()
        if key not in seen:
            seen.add(key)
            unique.append(r)

    if not unique:
        return f"No live listings matched '{query}' in '{location}'. Try broader keywords."

    lines = [f"LIVE JOB SEARCH: {query} ({location}) — {len(unique)} matches\n"]
    for i, j in enumerate(unique[:12], 1):
        sal = f" · {j['salary']}" if j.get("salary") and j["salary"] != "Not listed" else ""
        lines.append(
            f"{i}. {j['title']}\n"
            f"   Company: {j['company']} | Location: {j['location']}{sal} [{j['source']}]\n"
            f"   Apply: {j['url']}"
        )
    report = "\n".join(lines)
    if player:
        player.write_log(f"JOBS: Found {len(unique)} live listings for '{query}'.")
        if hasattr(player, "show_content"):
            player.show_content(f"JOB HUNTER · {query.upper()}", report)
    return report
