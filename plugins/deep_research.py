"""
Deep Multi-Source Web Research Synthesizer Plugin for SHAVIS.
Runs parallel web searches, fetches top articles via BeautifulSoup, compiles a cited
Markdown briefing, displays it in the HUD, and saves it under downloads/.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import requests
from bs4 import BeautifulSoup

def _downloads_dir() -> Path:
    try:
        from core.paths import data
        d = data("downloads")
        d.mkdir(parents=True, exist_ok=True)
        return d
    except Exception:
        d = Path(__file__).resolve().parent.parent / "downloads"
        d.mkdir(parents=True, exist_ok=True)
        return d

PLUGIN = {
    "name": "deep_research",
    "description": (
        "Performs deep multi-source web research on any topic, fetches top web pages, extracts "
        "key facts, saves a cited Markdown brief, and displays it in the HUD. "
        "Trigger when user asks for deep research, market analysis, technical comparison, or comprehensive summary."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {
                "type": "STRING",
                "description": "Research topic or question",
            },
            "save_report": {
                "type": "BOOLEAN",
                "description": "Whether to save the cited Markdown brief to downloads/ (default true)",
            },
        },
        "required": ["topic"],
    },
    "behavior": "NON_BLOCKING",
}


def _fetch_excerpt(url: str) -> str:
    try:
        r = requests.get(url, timeout=7, headers={"User-Agent": "Mozilla/5.0 SHAVIS-Research/1.0"})
        if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
            return ""
        soup = BeautifulSoup(r.text[:180000], "html.parser")
        for t in soup(["script", "style", "nav", "footer", "aside", "header"]):
            t.decompose()
        paras = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li"])]
        clean = " ".join(x for x in paras if len(x) > 40)
        return re.sub(r"\s+", " ", clean)[:1200]
    except Exception:
        return ""


def run(parameters: dict, player=None, session_memory=None) -> str:
    topic = (parameters.get("topic") or "").strip()
    save_report = parameters.get("save_report", True)
    if not topic:
        return "Please provide a topic for deep research."

    try:
        from actions.web_search import search_results
        queries = [topic, f"{topic} statistics benchmarks facts", f"{topic} pros cons comparison"]
        hits = []
        seen = set()
        for q in queries:
            for r in search_results(q, max_results=4):
                href = (r.get("url") or "").strip()
                if href and href not in seen:
                    seen.add(href)
                    hits.append({
                        "title": r.get("title", "Source"),
                        "href": href,
                        "body": r.get("snippet", ""),
                    })

        if not hits:
            return f"No web sources returned for '{topic}'."

        top_urls = [h["href"] for h in hits[:5]]
        with ThreadPoolExecutor(max_workers=5) as pool:
            excerpts = list(pool.map(_fetch_excerpt, top_urls))

        sections = [f"# Deep Research Brief: {topic}", f"_Generated {time.strftime('%Y-%m-%d %H:%M')}_\n"]
        sections.append("## Key Findings & Source Extracts")
        for idx, h in enumerate(hits[:6], 1):
            body = excerpts[idx - 1] if idx - 1 < len(excerpts) and excerpts[idx - 1] else (h.get("body") or "")
            sections.append(f"### {idx}. {h.get('title', 'Source')}\n- **URL**: {h.get('href')}\n- **Extract**: {body[:700]}\n")

        report = "\n".join(sections)
        saved_note = ""
        if save_report:
            dl_dir = _downloads_dir()
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", topic.lower()).strip("_")[:48] or "research"
            out_path = dl_dir / f"research_{slug}.md"
            out_path.write_text(report, encoding="utf-8")
            saved_note = f"\n\nSaved full brief to: {out_path}"

        if player:
            player.write_log(f"RESEARCH: Synthesized {len(hits[:6])} sources for '{topic}'.")
            if hasattr(player, "show_content"):
                player.show_content(f"RESEARCH · {topic[:36]}", report[:3800])

        return report[:3600] + saved_note
    except Exception as e:
        return f"Deep research error: {e}"
