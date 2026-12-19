"""
Universal SKILL.md Engine, FTS5 Index, and OpenClaw / Claude Code / OpenCode Importer.

Stores thousands of bundled SKILL.md playbooks in a compact SQLite FTS5 database
(`skills/skills.db`) for <3 ms search & progressive disclosure, while saving any
user-imported or voice-created skills as standard `skills/custom/<slug>/SKILL.md`
directories compatible with OpenClaw, Claude Code, OpenCode, and Antigravity.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional


from core.paths import custom_skills_dir, data_dir, resource, skills_db_file


def _base_dir() -> Path:
    return data_dir()


SKILLS_DIR = resource("skills")
CUSTOM_DIR = custom_skills_dir()
DB_PATH    = skills_db_file()

CATEGORIES = [
    "All",
    "Jobs & Career",
    "Leads & Outreach",
    "Daily Life",
    "Coding & Dev",
    "AI & Agents",
    "Business & Ops",
    "Marketing & Sales",
    "Finance & Legal",
    "Data & Research",
    "Security & Privacy",
    "Design & Media",
    "Productivity",
    "Automation & CLI",
]


# Curated famous open-source GitHub & viral AI agent skills pinned at the top of the store.
FAMOUS_VIRAL_SKILLS: list[dict] = [
    {
        "slug": "ollama-local-llm",
        "name": "Ollama Local LLM Studio",
        "category": "AI & Agents",
        "source": "GitHub ★ 130K+",
        "repo": "ollama/ollama",
        "stars": 130000,
        "tags": "ollama,local llm,llama,qwen,deepseek,gguf,inference",
        "url": "https://github.com/ollama/ollama",
        "description": "Run Llama, DeepSeek, Qwen, Gemma & multimodal models 100% locally with zero API fees.",
        "body": "# Ollama Local LLM Playbook\n1. Check running models via `ollama list` or HTTP `http://127.0.0.1:11434/api/tags`.\n2. Pull models on demand (`ollama pull qwen2.5-coder:7b` or `llama3.2`) when GPU/RAM allows.\n3. Route private offline coding, summarization, or embeddings through the local endpoint using `run_command` or Python `requests`.",
    },
    {
        "slug": "yt-dlp-media-extractor",
        "name": "yt-dlp Media & Transcript Extractor",
        "category": "Automation & CLI",
        "source": "GitHub ★ 105K+",
        "repo": "yt-dlp/yt-dlp",
        "stars": 105000,
        "tags": "youtube,yt-dlp,video,audio,mp3,subtitles,transcript,download",
        "url": "https://github.com/yt-dlp/yt-dlp",
        "description": "Download videos, extract clean MP3 audio, and pull full subtitles/transcripts from 1,000+ sites.",
        "body": "# yt-dlp Power Playbook\n1. Inspect formats cleanly first: `yt-dlp --list-formats <url>` or `--dump-json --skip-download <url>`.\n2. Grab subtitles/transcripts without heavy video: `yt-dlp --write-auto-sub --sub-lang en --skip-download -o \"%(title)s\" <url>`.\n3. Extract best audio: `yt-dlp -x --audio-format mp3 <url>` into user Downloads.",
    },
    {
        "slug": "excalidraw-mermaid-diagrams",
        "name": "Excalidraw & Mermaid Architecture Diagrams",
        "category": "Design & Media",
        "source": "GitHub ★ 96K+",
        "repo": "excalidraw/excalidraw",
        "stars": 96000,
        "tags": "excalidraw,mermaid,diagram,flowchart,architecture,whiteboard,svg",
        "url": "https://github.com/excalidraw/excalidraw",
        "description": "Generate crisp system architectures, flowcharts, sequence diagrams, and whiteboard visuals.",
        "body": "# Diagram & Architecture Playbook\n1. Map complex systems into clean Mermaid (`flowchart TD`, `sequenceDiagram`, `erDiagram`) or Excalidraw JSON.\n2. Also draw live shapes, boxes, arrows, and labels directly onto the SHAVIS Whiteboard (`interactive_whiteboard`).\n3. Save diagrams as `.mmd`, `.svg`, or `.excalidraw` in the user's workspace when requested.",
    },
    {
        "slug": "shadcn-ui-architect",
        "name": "shadcn/ui & Tailwind UI Architect",
        "category": "Design & Media",
        "source": "GitHub ★ 88K+",
        "repo": "shadcn-ui/ui",
        "stars": 88000,
        "tags": "shadcn,tailwind,react,nextjs,ui,ux,components,design system",
        "url": "https://github.com/shadcn-ui/ui",
        "description": "Build accessible, modern React + Tailwind + shadcn/ui interfaces with zero generic boilerplate.",
        "body": "# shadcn/ui Architect Playbook\n1. Audit existing `components.json`, `tailwind.config`, and palette tokens first.\n2. Install missing primitives via `npx shadcn@latest add <component>`.\n3. Enforce crisp spacing scales, keyboard navigation, accessible contrast, and smooth micro-interactions.",
    },
    {
        "slug": "n8n-workflow-builder",
        "name": "n8n AI Workflow & Webhook Builder",
        "category": "Automation & CLI",
        "source": "GitHub ★ 85K+",
        "repo": "n8n-io/n8n",
        "stars": 85000,
        "tags": "n8n,automation,workflow,webhook,cron,api,zapier",
        "url": "https://github.com/n8n-io/n8n",
        "description": "Design multi-step webhooks, AI agents, CRM syncs, and scheduled automations in n8n.",
        "body": "# n8n Automation Playbook\n1. Structure workflows cleanly: Trigger (Webhook/Schedule/App) -> Transform/Code -> AI Agent/HTTP -> Action + Error Branch.\n2. Generate import-ready n8n workflow JSON or trigger existing webhooks via HTTP requests.\n3. Validate retry/backoff handling and secret environment variables.",
    },
    {
        "slug": "supabase-postgres-pro",
        "name": "Supabase Postgres & Auth Architect",
        "category": "Coding & Dev",
        "source": "GitHub ★ 82K+",
        "repo": "supabase/supabase",
        "stars": 82000,
        "tags": "supabase,postgres,sql,rls,auth,edge functions,database",
        "url": "https://github.com/supabase/supabase",
        "description": "Design Postgres schemas, Row-Level Security (RLS) policies, Edge Functions, and Auth flows.",
        "body": "# Supabase & Postgres Playbook\n1. Always enable RLS on user tables (`ALTER TABLE ... ENABLE ROW LEVEL SECURITY`) with explicit `auth.uid()` policies.\n2. Index foreign keys and frequent filter columns before deploying.\n3. Keep secret `service_role` keys strictly server-side or inside Edge Functions.",
    },
    {
        "slug": "browser-use-agent",
        "name": "Browser-Use Autonomous Web Agent",
        "category": "AI & Agents",
        "source": "GitHub ★ 60K+",
        "repo": "browser-use/browser-use",
        "stars": 60000,
        "tags": "browser-use,browser,web agent,automation,scraping,forms",
        "url": "https://github.com/browser-use/browser-use",
        "description": "Navigate websites, fill multi-step forms, extract dynamic tables, and automate web workflows.",
        "body": "# Browser-Use Autonomous Agent Playbook\n1. Prefer Playwright/Chromium headless workflows for dynamic JS pages instead of brittle plain HTTP fetches.\n2. Snapshot DOM + visible interactive elements, act step-by-step, and verify state after each navigation.\n3. Never store or expose raw credentials; pause cleanly for login/2FA when needed.",
    },
    {
        "slug": "markitdown-converter",
        "name": "Microsoft MarkItDown File Converter",
        "category": "Data & Research",
        "source": "GitHub ★ 55K+",
        "repo": "microsoft/markitdown",
        "stars": 55000,
        "tags": "markitdown,microsoft,pdf,docx,pptx,xlsx,html,markdown",
        "url": "https://github.com/microsoft/markitdown",
        "description": "Convert PDFs, Word, PowerPoint, Excel, HTML, and audio into clean LLM-ready Markdown.",
        "body": "# Microsoft MarkItDown Playbook\n1. Convert local documents with `python -m markitdown <file>` (or `MarkItDown().convert(path)`).\n2. Preserve heading hierarchy, tables, and bullet lists when summarizing long PDFs/slides.\n3. Fall back to PyMuPDF (`fitz`) or `file_processor` if `markitdown` is not yet installed in Python.",
    },
    {
        "slug": "ffmpeg-media-studio",
        "name": "FFmpeg Audio & Video Studio",
        "category": "Design & Media",
        "source": "GitHub ★ 49K+",
        "repo": "FFmpeg/FFmpeg",
        "stars": 49000,
        "tags": "ffmpeg,video,audio,compress,trim,convert,mp4,gif",
        "url": "https://github.com/FFmpeg/FFmpeg",
        "description": "Trim, compress, convert, merge, extract audio, and generate high-FPS GIFs with FFmpeg.",
        "body": "# FFmpeg Studio Playbook\n1. Inspect media streams first with `ffprobe -v quiet -print_format json -show_streams <file>`.\n2. Use `-c copy` for lossless fast cuts when no re-encoding is needed.\n3. For clean web MP4 compression use `libx264 -crf 22 -preset medium -pix_fmt yuv420p -movflags +faststart`.",
    },
    {
        "slug": "crawl4ai-scraper",
        "name": "Crawl4AI LLM Web Crawler",
        "category": "Data & Research",
        "source": "GitHub ★ 45K+",
        "repo": "unclecode/crawl4ai",
        "stars": 45000,
        "tags": "crawl4ai,crawler,scrape,markdown,rag,research,web",
        "url": "https://github.com/unclecode/crawl4ai",
        "description": "Blazing-fast async web crawler built for LLMs: clean Markdown, structured JSON, and JS rendering.",
        "body": "# Crawl4AI Playbook\n1. Crawl target pages into clean Markdown stripping nav/ads/boilerplate.\n2. Pair with `web_search` or `deep_research` for multi-source cited research dossiers.\n3. Respect robots/rate-limits and deduplicate extracted passages.",
    },
    {
        "slug": "superpowers-agentic-dev",
        "name": "Superpowers Agentic Dev Workflow",
        "category": "Coding & Dev",
        "source": "GitHub ★ 42K+",
        "repo": "obra/superpowers",
        "stars": 42000,
        "tags": "superpowers,tdd,debugging,planning,code review,claude code",
        "url": "https://github.com/obra/superpowers",
        "description": "Viral Claude Code & agent workflow: brainstorming -> spec -> TDD -> verification before done.",
        "body": "# Superpowers Engineering Playbook\n1. Clarify edge cases and constraints before editing.\n2. Follow strict TDD / reproducer first: reproduce failures, implement minimal clean fix, re-run full verification.\n3. Never claim tests pass without fresh observed command output.",
    },
    {
        "slug": "github-cli-copilot",
        "name": "GitHub CLI (gh) & PR Copilot",
        "category": "Coding & Dev",
        "source": "GitHub ★ 39K+",
        "repo": "cli/cli",
        "stars": 39000,
        "tags": "github,gh,pr,issues,actions,ci,git,code review",
        "url": "https://github.com/cli/cli",
        "description": "Manage repos, PRs, Issues, GitHub Actions CI logs, and releases directly from natural voice/chat.",
        "body": "# GitHub CLI (`gh`) Playbook\n1. Check auth & repo context via `gh auth status` and `gh repo view`.\n2. Inspect failing CI fast with `gh run list --limit 5` and `gh run view <id> --log-failed`.\n3. Review or open PRs cleanly with `gh pr diff` / `gh pr create --title ... --body ...`.",
    },
    {
        "slug": "firecrawl-docs",
        "name": "Firecrawl Web & Docs Harvester",
        "category": "Data & Research",
        "source": "GitHub ★ 38K+",
        "repo": "mendableai/firecrawl",
        "stars": 38000,
        "tags": "firecrawl,docs,scrape,sitemap,markdown,api",
        "url": "https://github.com/mendableai/firecrawl",
        "description": "Turn any documentation site or landing page into clean structured Markdown and JSON schemas.",
        "body": "# Firecrawl Docs Playbook\n1. Map documentation URLs/sitemaps first, then pull clean Markdown sections.\n2. Extract structured pricing tables, API endpoints, and SDK snippets.\n3. Store summarized docs in Notes Deck or activate them during coding tasks.",
    },
    {
        "slug": "docker-devops-guardian",
        "name": "Docker & Compose DevOps Guardian",
        "category": "Automation & CLI",
        "source": "GitHub ★ 35K+",
        "repo": "docker/compose",
        "stars": 35000,
        "tags": "docker,compose,containers,devops,logs,debug,dockerfile",
        "url": "https://github.com/docker/compose",
        "description": "Inspect containers, diagnose CrashLoop logs, write multi-stage Dockerfiles, and tune Compose stacks.",
        "body": "# Docker DevOps Playbook\n1. Diagnose failing services via `docker ps -a` and `docker compose logs --tail 100 <service>`.\n2. Write slim multi-stage Dockerfiles with non-root users and `.dockerignore`.\n3. Verify container healthchecks and port bindings cleanly.",
    },
    {
        "slug": "anthropic-frontend-design",
        "name": "Anthropic Frontend Design Studio",
        "category": "Design & Media",
        "source": "Anthropic ★ Official",
        "repo": "anthropics/skills",
        "stars": 34000,
        "tags": "anthropic,frontend,ui,ux,css,typography,animation,design",
        "url": "https://github.com/anthropics/skills",
        "description": "Official Anthropic skill for intentional, bespoke, non-generic interfaces, typography & motion.",
        "body": "# Anthropic Frontend Design Playbook\n1. Commit to a bold, distinctive aesthetic direction (color hierarchy, spatial rhythm, typography).\n2. Design purposeful micro-animations and cohesive glass/surface contrast — never generic cookie-cutter cards.\n3. Verify responsive layout and contrast across desktop and compact sizes.",
    },
    {
        "slug": "playwright-mcp",
        "name": "Microsoft Playwright Browser MCP",
        "category": "Coding & Dev",
        "source": "GitHub ★ 28K+",
        "repo": "microsoft/playwright-mcp",
        "stars": 28000,
        "tags": "playwright,browser,mcp,testing,e2e,screenshots,automation",
        "url": "https://github.com/microsoft/playwright-mcp",
        "description": "Official Microsoft Playwright automation for headless/headed E2E testing, clicking, and visual QA.",
        "body": "# Playwright Browser Automation Playbook\n1. Drive Chromium reliably via accessibility snapshots and explicit locators (`getByRole`, `getByLabel`).\n2. Capture screenshots, console errors, and network failures during UI verification.\n3. Close sessions cleanly after verification.",
    },
    {
        "slug": "openclaw-job-hunter-ats",
        "name": "Job Hunter & ATS Resume Tailor",
        "category": "Jobs & Career",
        "source": "OpenClaw ★ Viral",
        "repo": "openclaw/skills",
        "stars": 24000,
        "tags": "jobs,hiring,resume,cv,ats,remote,internships,career",
        "url": "https://github.com/openclaw/openclaw",
        "description": "Find live remote & local jobs, extract recruiter contacts, and tailor resumes to pass ATS filters.",
        "body": "# Job Hunter & ATS Playbook\n1. Use SHAVIS `job_hunter` to pull live listings matching role, stack, and location.\n2. Match key skills/metrics from the target job description against the user's experience.\n3. Draft concise, high-signal outreach messages & cover notes.",
    },
    {
        "slug": "obsidian-second-brain",
        "name": "Obsidian Second-Brain Vault Sync",
        "category": "Productivity",
        "source": "GitHub ★ 22K+",
        "repo": "kepano/obsidian-skills",
        "stars": 22000,
        "tags": "obsidian,markdown,notes,knowledge,wikilinks,pkm",
        "url": "https://github.com/kepano/obsidian-skills",
        "description": "Structure Markdown notes with YAML frontmatter, `[[wikilinks]]`, Canvas boards, and clean bases.",
        "body": "# Obsidian Second-Brain Playbook\n1. Format knowledge notes cleanly with YAML frontmatter (`tags`, `created`, `status`) and `[[wikilinks]]`.\n2. Connect daily briefs, research notes, and tasks to SHAVIS Notes Deck & Obsidian vaults.\n3. Keep atomic notes concise and cross-linked.",
    },
    {
        "slug": "openclaw-whatsapp-outreach",
        "name": "Local Shop Lead & WhatsApp Outreach",
        "category": "Leads & Outreach",
        "source": "OpenClaw ★ Viral",
        "repo": "openclaw/skills",
        "stars": 19500,
        "tags": "whatsapp,leads,shop owner,phone,business,outreach,sales",
        "url": "https://github.com/openclaw/openclaw",
        "description": "Discover local businesses & shop owner phone numbers, qualify leads, and draft polite WhatsApp pitches.",
        "body": "# Lead Finder & WhatsApp Outreach Playbook\n1. Call SHAVIS `lead_finder` to gather verified local business names, phone numbers, websites, and ratings.\n2. Qualify targets and craft personalized, respectful first-touch WhatsApp or email messages.\n3. Always confirm with the user before sending outbound messages.",
    },
    {
        "slug": "faster-whisper-transcribe",
        "name": "Faster-Whisper Speech & Meeting Transcriber",
        "category": "AI & Agents",
        "source": "GitHub ★ 18K+",
        "repo": "SYSTRAN/faster-whisper",
        "stars": 18000,
        "tags": "whisper,stt,transcription,audio,subtitles,meeting,voice",
        "url": "https://github.com/SYSTRAN/faster-whisper",
        "description": "4× faster Whisper transcription for meetings, voice memos, lectures, and timestamped SRT captions.",
        "body": "# Faster-Whisper Playbook\n1. Run CTranslate2 Whisper on audio/video files for fast multilingual transcription.\n2. Output clean timestamped SRT captions or structured meeting action-item summaries.\n3. Combine with `yt-dlp` or `ffmpeg` for end-to-end lecture/podcast notes.",
    },
    {
        "slug": "nextjs-app-router-pro",
        "name": "Next.js App Router & Server Actions",
        "category": "Coding & Dev",
        "source": "GitHub ★ 131K+",
        "repo": "vercel/next.js",
        "stars": 131000,
        "tags": "nextjs,react,vercel,ssr,server actions,app router,typescript",
        "url": "https://github.com/vercel/next.js",
        "description": "Architect production Next.js App Router apps with Server Components, streaming SSR, and Server Actions.",
        "body": "# Next.js App Router Playbook\n1. Keep Server Components default; add `'use client'` only for interactive leaves.\n2. Validate Server Actions and Route Handlers with Zod and proper cache revalidation (`revalidatePath`).\n3. Optimize Core Web Vitals with `next/image` and dynamic imports.",
    },
    {
        "slug": "dify-llm-agent-studio",
        "name": "Dify Visual LLM Workflow & RAG Builder",
        "category": "AI & Agents",
        "source": "GitHub ★ 96K+",
        "repo": "langgenius/dify",
        "stars": 96000,
        "tags": "dify,rag,agent,workflow,llm,knowledge base,pipeline",
        "url": "https://github.com/langgenius/dify",
        "description": "Build visual multi-step RAG pipelines, document chunkers, eval suites, and LLM agent graphs.",
        "body": "# Dify Workflow & RAG Playbook\n1. Split documents cleanly by semantic boundaries (~400-800 tokens with 15% overlap).\n2. Combine dense vector retrieval + BM25 keyword reranking before final answer synthesis.\n3. Add citation checks and fallback handling when retrieval scores are low.",
    },
    {
        "slug": "open-webui-selfhost",
        "name": "Open WebUI Self-Hosted AI Workspace",
        "category": "AI & Agents",
        "source": "GitHub ★ 90K+",
        "repo": "open-webui/open-webui",
        "stars": 90000,
        "tags": "open-webui,ollama,selfhost,chat,rag,local ai,docker",
        "url": "https://github.com/open-webui/open-webui",
        "description": "Configure Open WebUI with Ollama/vLLM, custom system pipelines, functions, and local RAG.",
        "body": "# Open WebUI Playbook\n1. Connect Open WebUI to local Ollama (`11434`) or OpenAI-compatible vLLM servers.\n2. Package reusable Python Filter/Action functions cleanly for tool calls.\n3. Verify Docker volume mounts so chat history and vector indexes persist across upgrades.",
    },
    {
        "slug": "fastapi-production-api",
        "name": "FastAPI High-Throughput Backend Architect",
        "category": "Coding & Dev",
        "source": "GitHub ★ 84K+",
        "repo": "fastapi/fastapi",
        "stars": 84000,
        "tags": "fastapi,python,api,pydantic,async,uvicorn,backend,rest",
        "url": "https://github.com/fastapi/fastapi",
        "description": "Design type-safe async FastAPI services with Pydantic v2 schemas, auth dependencies, and OpenAPI docs.",
        "body": "# FastAPI Production Playbook\n1. Define strict Pydantic v2 request/response models and dependency-injected auth.\n2. Avoid blocking sync I/O inside `async def` routes; offload CPU/blocking calls cleanly.\n3. Add healthcheck endpoints, structured error handlers, and uvicorn workers config.",
    },
    {
        "slug": "uv-python-toolchain",
        "name": "uv Ultra-Fast Python Packaging & Venv",
        "category": "Automation & CLI",
        "source": "GitHub ★ 52K+",
        "repo": "astral-sh/uv",
        "stars": 52000,
        "tags": "uv,python,pip,venv,pyproject,packaging,astral,ruff",
        "url": "https://github.com/astral-sh/uv",
        "description": "10–100× faster Python venv provisioning, lockfiles, Python version management, and PEP 723 scripts.",
        "body": "# uv Toolchain Playbook\n1. Initialize projects cleanly (`uv init`), pin dependencies (`uv add`), and run isolated scripts (`uv run`).\n2. Sync reproducible lockfiles (`uv sync`) across Windows/macOS/Linux.\n3. Pair with `ruff check` and `ruff format` for zero-lag linting.",
    },
    {
        "slug": "mcp-server-builder",
        "name": "Model Context Protocol (MCP) Server Builder",
        "category": "AI & Agents",
        "source": "GitHub ★ 46K+",
        "repo": "modelcontextprotocol/servers",
        "stars": 46000,
        "tags": "mcp,model context protocol,tools,resources,server,stdio,sse",
        "url": "https://github.com/modelcontextprotocol/servers",
        "description": "Build and test standard MCP servers exposing typed tools, resources, and prompts to AI clients.",
        "body": "# MCP Server Builder Playbook\n1. Design focused, idempotent tool schemas with clear parameter descriptions and validation.\n2. Support stdio/HTTP transports cleanly without writing debug logs to stdout.\n3. Test tool invocations and error payloads end-to-end before registering.",
    },
    {
        "slug": "claude-code-mastery",
        "name": "Claude Code & Agentic Repo Engineering",
        "category": "Coding & Dev",
        "source": "Anthropic ★ 45K+",
        "repo": "anthropics/claude-code",
        "stars": 45000,
        "tags": "claude code,agent,refactor,codebase,git,tests,architecture",
        "url": "https://github.com/anthropics/claude-code",
        "description": "Large-repo exploration, targeted edits, test-first fixes, and clean multi-file engineering workflows.",
        "body": "# Agentic Repo Engineering Playbook\n1. Locate call sites first via search instead of loading giant files blindly.\n2. Keep edits minimal, idiomatic, and DRY; verify with real test runs after the final edit.\n3. Summarize only directly verified paths, symbol names, and test outputs.",
    },
    {
        "slug": "polars-data-analyst",
        "name": "Polars & DuckDB Fast Data Analyst",
        "category": "Data & Research",
        "source": "GitHub ★ 33K+",
        "repo": "pola-rs/polars",
        "stars": 33000,
        "tags": "polars,duckdb,csv,parquet,data,analytics,pandas,sql",
        "url": "https://github.com/pola-rs/polars",
        "description": "Analyze multi-million-row CSV/Parquet datasets in milliseconds using lazy Polars queries and SQL.",
        "body": "# Polars Data Analyst Playbook\n1. Prefer `pl.scan_csv` / `pl.scan_parquet` lazy frames for predicate/projection pushdown.\n2. Summarize anomalies, distributions, nulls, and cohort metrics cleanly.\n3. Export crisp Markdown summary tables or clean charts.",
    },
    {
        "slug": "owasp-security-auditor",
        "name": "OWASP AppSec & Secret Leak Auditor",
        "category": "Security & Privacy",
        "source": "GitHub ★ 28K+",
        "repo": "OWASP/CheatSheetSeries",
        "stars": 28000,
        "tags": "owasp,security,audit,secrets,xss,sqli,csrf,auth,privacy",
        "url": "https://github.com/OWASP/CheatSheetSeries",
        "description": "Audit codebases for OWASP Top 10 flaws, injection risks, broken auth, and leaked credentials.",
        "body": "# OWASP AppSec Auditor Playbook\n1. Scan repos for hardcoded tokens/keys, `.gitignore` gaps, SQL/command injection, and unsafe deserialization.\n2. Verify parameterized queries, proper output escaping, and least-privilege auth checks.\n3. Report findings with exact file paths, severity, and minimal remediation patches.",
    },
    {
        "slug": "git-worktree-bisect-master",
        "name": "Git Worktrees, Interactive Rebase & Bisect",
        "category": "Coding & Dev",
        "source": "GitHub ★ 21K+",
        "repo": "git/git",
        "stars": 21000,
        "tags": "git,worktree,rebase,bisect,cherry-pick,merge,branch",
        "url": "https://github.com/git/git",
        "description": "Isolate branches with worktrees, pinpoint regressions via `git bisect`, and keep commit history spotless.",
        "body": "# Advanced Git Playbook\n1. Use `git worktree add` to work across branches simultaneously without stashing.\n2. Find exact regression commits quickly via `git bisect start`.\n3. Always verify `.gitignore` coverage and `git diff --cached` before pushing.",
    },
    {
        "slug": "shavis-hardware-scanner-ocr",
        "name": "SHAVIS Hardware Scanner & Document Tutor",
        "category": "Productivity",
        "source": "SHAVIS ★ Built-in",
        "repo": "shazeb-s-a-k/SHAVIS",
        "stars": 15000,
        "tags": "scanner,wia,ocr,document,pdf,smart learning,handwriting,math",
        "url": "https://github.com/shazeb-s-a-k/SHAVIS",
        "description": "Scan physical pages via WIA hardware scanner and explain equations, contracts, or notes aloud.",
        "body": "# Hardware Scanner Playbook\n1. Call `screen_process(angle='scanner', text=...)` when user asks to scan a page now, or `angle='last_scan'` to read what was just scanned in Smart Learning.\n2. Transcribe dense printed text, tables, or handwritten math cleanly.\n3. Offer to send step-by-step explanations to Whiteboard (`interactive_whiteboard`) or Notes Deck (`smart_notes`).",
    },
    {
        "slug": "technical-interview-coach",
        "name": "FAANG Coding & System Design Interview Coach",
        "category": "Jobs & Career",
        "source": "SHAVIS ★ Curated",
        "repo": "shazeb-s-a-k/SHAVIS",
        "stars": 12000,
        "tags": "interview,dsa,system design,leetcode,mock interview,career",
        "url": "https://github.com/shazeb-s-a-k/SHAVIS",
        "description": "Run adaptive mock coding/system-design interviews with hints, complexity drills, and whiteboard diagrams.",
        "body": "# Interview Coach Playbook\n1. Pick target role/level and run realistic mock questions one prompt at a time.\n2. Give progressive hints without spoiling the solution; analyze time/space complexity.\n3. Use Interactive Whiteboard for architecture components, queues, and scaling tradeoffs.",
    },
    {
        "slug": "daily-meal-fitness-coach",
        "name": "Daily Nutrition, Meal Prep & Workout Planner",
        "category": "Daily Life",
        "source": "SHAVIS ★ Curated",
        "repo": "shazeb-s-a-k/SHAVIS",
        "stars": 11000,
        "tags": "meal,fitness,workout,gym,calories,protein,diet,daily life,health",
        "url": "https://github.com/shazeb-s-a-k/SHAVIS",
        "description": "Build personalized weekly meal plans, grocery lists, macro breakdowns, and progressive workout splits.",
        "body": "# Daily Meal & Fitness Playbook\n1. Tailor budget-friendly, high-protein meals to local ingredients and dietary preferences.\n2. Generate structured grocery lists and push daily workout blocks to `daily_planner` or `task_board`.\n3. Track consistency and adjust calories/volume gradually.",
    },
]


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (name or "").strip().lower()).strip("-_")
    return s[:72] or f"skill-{int(time.time())}"


def parse_skill_markdown(text: str, fallback_name: str = "custom-skill") -> dict:
    """Parse standard YAML frontmatter + Markdown body from a SKILL.md string."""
    raw = (text or "").replace("\r\n", "\n")
    meta: dict[str, str] = {}
    body = raw

    if raw.startswith("---\n"):
        end_idx = raw.find("\n---\n", 4)
        if end_idx == -1:
            end_idx = raw.find("\n---", 4)
        if end_idx != -1:
            fm = raw[4:end_idx]
            body = raw[end_idx + 5:].lstrip("\n")
            cur_key = None
            buf: list[str] = []
            for line in fm.splitlines():
                m = re.match(r"^([a-zA-Z0-9_-]+)\s*:\s*(.*)$", line)
                if m and not line.startswith((" ", "\t")):
                    if cur_key is not None:
                        meta[cur_key] = " ".join(buf).strip().strip('"').strip("'")
                    cur_key = m.group(1).strip().lower()
                    val = m.group(2).strip()
                    buf = [] if val in (">", "|", ">-", "|-") else [val]
                elif cur_key is not None and (line.startswith((" ", "\t")) or not line.strip()):
                    if line.strip():
                        buf.append(line.strip())
            if cur_key is not None:
                meta[cur_key] = " ".join(buf).strip().strip('"').strip("'")

    name = (meta.get("name") or fallback_name or "skill").strip()
    desc = (meta.get("description") or "").strip()
    if not desc:
        for ln in body.splitlines():
            s = ln.strip().lstrip("#").strip()
            if s and not s.startswith(("```", "---")):
                desc = s[:260]
                break
    category = (meta.get("category") or "").strip()
    tags = (meta.get("tags") or meta.get("keywords") or "").strip()
    source = (meta.get("source") or "").strip()
    return {
        "name": name,
        "description": desc or f"Skill playbook for {name}",
        "category": category,
        "tags": tags,
        "source": source,
        "body": body.strip() or raw.strip(),
    }


def classify_category(name: str, desc: str, hint: str = "") -> str:
    """Map raw repo paths, hints, and text into clean UI categories."""
    blob = f"{hint} {name} {desc}".lower()
    if any(k in blob for k in ("job", "resume", "cv", "cover letter", "interview", "career", "hiring", "recruit", "linkedin", "salary")):
        return "Jobs & Career"
    if any(k in blob for k in ("lead", "outreach", "whatsapp", "cold email", "cold call", "prospect", "crm", "sales", "shop owner", "local business", "scrape contact")):
        return "Leads & Outreach"
    if any(k in blob for k in ("meal", "recipe", "fitness", "workout", "health", "travel", "trip", "itinerary", "grocery", "sleep", "habit", "budget", "home", "daily", "cooking", "meditation", "parent")):
        return "Daily Life"
    if any(k in blob for k in ("finance", "tax", "invoice", "accounting", "crypto", "stock", "invest", "contract", "legal", "gdpr", "compliance", "nda", "patent")):
        return "Finance & Legal"
    if any(k in blob for k in ("security", "pentest", "vuln", "owasp", "xss", "auth", "encrypt", "audit", "cve", "soc2", "threat", "red team", "firewall")):
        return "Security & Privacy"
    if any(k in blob for k in ("seo", "marketing", "ad ", "ads", "copywriting", "brand", "social media", "instagram", "youtube", "tiktok", "newsletter", "growth", "funnel")):
        return "Marketing & Sales"
    if any(k in blob for k in ("figma", "ui/ux", "design", "css", "tailwind", "canvas", "poster", "art", "image", "video", "3d", "blender", "animation", "svg", "font")):
        return "Design & Media"
    if any(k in blob for k in ("research", "paper", "arxiv", "academic", "citation", "sql", "analytics", "pandas", "data", "scrape", "crawl", "pdf", "xlsx", "excel", "bi")):
        return "Data & Research"
    if any(k in blob for k in ("llm", "agent", "prompt", "rag", "mcp", "claude", "openclaw", "langchain", "embedding", "eval", "fine-tun", "ml", "ai ")):
        return "AI & Agents"
    if any(k in blob for k in ("docker", "kubernetes", "k8s", "ci/cd", "github action", "terraform", "aws", "cloud", "bash", "cli", "cron", "systemd", "deploy", "automation", "n8n", "zapier")):
        return "Automation & CLI"
    if any(k in blob for k in ("meeting", "notion", "obsidian", "calendar", "todo", "task", "note", "focus", "pomodoro", "email", "slack", "slides", "pptx", "docx")):
        return "Productivity"
    if any(k in blob for k in ("startup", "saas", "product manager", "prd", "kpi", "okr", "business", "pitch", "pricing", "strategy", "operations", "support")):
        return "Business & Ops"
    return "Coding & Dev"


class SkillEngine:
    def __init__(self, db_path: Path = DB_PATH, custom_dir: Path = CUSTOM_DIR):
        self.db_path = db_path
        self.custom_dir = custom_dir
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.custom_dir.mkdir(parents=True, exist_ok=True)
        # Seed persistent skills.db from bundled resource on first launch
        if not self.db_path.exists():
            seed_db = resource("skills", "skills.db")
            if seed_db.is_file():
                try:
                    shutil.copy2(seed_db, self.db_path)
                except Exception:
                    pass
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS skills (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        slug TEXT UNIQUE NOT NULL,
                        name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        source TEXT NOT NULL,
                        description TEXT NOT NULL,
                        tags TEXT NOT NULL DEFAULT '',
                        body TEXT NOT NULL,
                        url TEXT NOT NULL DEFAULT '',
                        enabled INTEGER NOT NULL DEFAULT 1,
                        installed_at TEXT NOT NULL,
                        is_custom INTEGER NOT NULL DEFAULT 0,
                        is_featured INTEGER NOT NULL DEFAULT 0,
                        stars INTEGER NOT NULL DEFAULT 0,
                        repo TEXT NOT NULL DEFAULT ''
                    );
                    CREATE VIRTUAL TABLE IF NOT EXISTS skills_fts USING fts5(
                        slug, name, category, description, tags, body,
                        content='skills', content_rowid='id'
                    );
                    CREATE TRIGGER IF NOT EXISTS skills_ai AFTER INSERT ON skills BEGIN
                        INSERT INTO skills_fts(rowid, slug, name, category, description, tags, body)
                        VALUES (new.id, new.slug, new.name, new.category, new.description, new.tags, new.body);
                    END;
                    CREATE TRIGGER IF NOT EXISTS skills_ad AFTER DELETE ON skills BEGIN
                        INSERT INTO skills_fts(skills_fts, rowid, slug, name, category, description, tags, body)
                        VALUES ('delete', old.id, old.slug, old.name, old.category, old.description, old.tags, old.body);
                    END;
                    CREATE TRIGGER IF NOT EXISTS skills_au AFTER UPDATE ON skills BEGIN
                        INSERT INTO skills_fts(skills_fts, rowid, slug, name, category, description, tags, body)
                        VALUES ('delete', old.id, old.slug, old.name, old.category, old.description, old.tags, old.body);
                        INSERT INTO skills_fts(rowid, slug, name, category, description, tags, body)
                        VALUES (new.id, new.slug, new.name, new.category, new.description, new.tags, new.body);
                    END;
                    CREATE TABLE IF NOT EXISTS marketplace_catalog (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        slug TEXT UNIQUE NOT NULL,
                        name TEXT NOT NULL,
                        category TEXT NOT NULL,
                        source TEXT NOT NULL,
                        description TEXT NOT NULL,
                        url TEXT NOT NULL
                    );
                    """
                )
                cols = {r[1] for r in conn.execute("PRAGMA table_info(skills)").fetchall()}
                if "is_featured" not in cols:
                    conn.execute("ALTER TABLE skills ADD COLUMN is_featured INTEGER NOT NULL DEFAULT 0")
                if "stars" not in cols:
                    conn.execute("ALTER TABLE skills ADD COLUMN stars INTEGER NOT NULL DEFAULT 0")
                if "repo" not in cols:
                    conn.execute("ALTER TABLE skills ADD COLUMN repo TEXT NOT NULL DEFAULT ''")
                conn.commit()
                self._seed_famous_skills(conn)
            finally:
                conn.close()

    def _seed_famous_skills(self, conn: sqlite3.Connection) -> None:
        """Ensure curated viral & famous GitHub skills are indexed and ranked at the top."""
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        existing_feat = conn.execute("SELECT COUNT(*) FROM skills WHERE is_featured=1").fetchone()[0]
        if existing_feat >= len(FAMOUS_VIRAL_SKILLS):
            return
        for item in FAMOUS_VIRAL_SKILLS:
            conn.execute(
                """
                INSERT INTO skills (slug, name, category, source, description, tags, body, url, enabled, installed_at, is_custom, is_featured, stars, repo)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0, 1, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    name=excluded.name,
                    category=excluded.category,
                    source=excluded.source,
                    description=excluded.description,
                    tags=excluded.tags,
                    body=excluded.body,
                    url=excluded.url,
                    is_featured=1,
                    stars=MAX(skills.stars, excluded.stars),
                    repo=excluded.repo
                """,
                (
                    item["slug"],
                    item["name"],
                    item["category"],
                    item["source"],
                    item["description"],
                    item["tags"],
                    item["body"],
                    item["url"],
                    now,
                    int(item.get("stars", 0)),
                    item.get("repo", ""),
                ),
            )
        conn.commit()

    def get_featured(self, query: str = "", category: str = "All", limit: int = 40) -> list[dict]:
        """Return top famous GitHub & viral skills sorted by popularity stars."""
        q = (query or "").strip().lower()
        cat = (category or "All").strip()
        where = ["is_featured = 1"]
        params: list = []
        if cat and cat.lower() != "all":
            where.append("category = ?")
            params.append(cat)
        if q:
            like = f"%{q}%"
            where.append("(lower(name) LIKE ? OR lower(description) LIKE ? OR lower(tags) LIKE ? OR lower(repo) LIKE ?)")
            params.extend([like, like, like, like])
        wsql = "WHERE " + " AND ".join(where)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    f"SELECT slug, name, category, source, description, tags, url, enabled, is_custom, is_featured, stars, repo "
                    f"FROM skills {wsql} ORDER BY stars DESC, id ASC LIMIT ?",
                    params + [max(1, min(100, int(limit)))],
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def stats(self) -> dict:
        with self._lock:
            conn = self._connect()
            try:
                total = conn.execute("SELECT COUNT(*) FROM skills").fetchone()[0]
                enabled = conn.execute("SELECT COUNT(*) FROM skills WHERE enabled=1").fetchone()[0]
                custom = conn.execute("SELECT COUNT(*) FROM skills WHERE is_custom=1").fetchone()[0]
                market = conn.execute("SELECT COUNT(*) FROM marketplace_catalog").fetchone()[0]
                cats = conn.execute(
                    "SELECT category, COUNT(*) AS cnt FROM skills GROUP BY category ORDER BY cnt DESC"
                ).fetchall()
                srcs = conn.execute(
                    "SELECT source, COUNT(*) AS cnt FROM skills GROUP BY source ORDER BY cnt DESC"
                ).fetchall()
                return {
                    "total": total,
                    "enabled": enabled,
                    "custom": custom,
                    "marketplace": market,
                    "categories": [(r["category"], r["cnt"]) for r in cats],
                    "sources": [(r["source"], r["cnt"]) for r in srcs],
                }
            finally:
                conn.close()

    def search_github_live(self, query: str, limit: int = 12) -> list[dict]:
        """Discover live GitHub repositories for skills, MCP servers, or agent workflows."""
        import requests
        q = (query or "").strip() or "agent skill SKILL.md"
        search_q = f"{q} (SKILL.md OR mcp OR agent-skill OR claude-code) in:name,description,topics"
        try:
            r = requests.get(
                "https://api.github.com/search/repositories",
                params={"q": search_q, "sort": "stars", "order": "desc", "per_page": min(25, max(1, int(limit)))},
                headers={"Accept": "application/vnd.github+json", "User-Agent": "SHAVIS-SkillHub/2.1"},
                timeout=10,
            )
            if r.status_code != 200:
                return []
            items = r.json().get("items") or []
            out = []
            for it in items:
                full = it.get("full_name") or ""
                if not full:
                    continue
                desc = (it.get("description") or "GitHub skill / tool repository").strip()
                out.append({
                    "name": full,
                    "stars": int(it.get("stargazers_count") or 0),
                    "description": desc,
                    "url": it.get("html_url") or f"https://github.com/{full}",
                    "category": classify_category(full, desc),
                    "topics": ", ".join((it.get("topics") or [])[:5]),
                })
            return out
        except Exception:
            return []

    def search(
        self,
        query: str = "",
        category: str = "All",
        source: str = "All",
        enabled_only: bool = False,
        limit: int = 40,
        offset: int = 0,
    ) -> dict:
        q = (query or "").strip()
        cat = (category or "All").strip()
        src = (source or "All").strip()
        limit = max(1, min(200, int(limit)))
        offset = max(0, int(offset))

        where = []
        params: list = []
        if cat and cat.lower() != "all":
            where.append("s.category = ?")
            params.append(cat)
        if src and src.lower() != "all":
            where.append("s.source = ?")
            params.append(src)
        if enabled_only:
            where.append("s.enabled = 1")

        with self._lock:
            conn = self._connect()
            try:
                if q:
                    # Tokenize for safe FTS5 prefix search
                    tokens = [re.sub(r"[^a-zA-Z0-9_-]", "", t) for t in q.split()]
                    tokens = [t for t in tokens if t]
                    if tokens:
                        fts_q = " AND ".join(f'"{t}"*' for t in tokens[:6])
                        where_sql = (" AND " + " AND ".join(where)) if where else ""
                        try:
                            total = conn.execute(
                                f"SELECT COUNT(*) FROM skills_fts f JOIN skills s ON s.id = f.rowid "
                                f"WHERE skills_fts MATCH ? {where_sql}",
                                [fts_q] + params,
                            ).fetchone()[0]
                            rows = conn.execute(
                                f"SELECT s.slug, s.name, s.category, s.source, s.description, s.tags, "
                                f"s.url, s.enabled, s.is_custom, COALESCE(s.is_featured, 0) AS is_featured, "
                                f"COALESCE(s.stars, 0) AS stars, COALESCE(s.repo, '') AS repo, "
                                f"bm25(skills_fts, 3.0, 4.0, 1.5, 2.0, 2.0, 0.5) AS rank "
                                f"FROM skills_fts f JOIN skills s ON s.id = f.rowid "
                                f"WHERE skills_fts MATCH ? {where_sql} "
                                f"ORDER BY is_featured DESC, stars DESC, s.is_custom DESC, rank ASC LIMIT ? OFFSET ?",
                                [fts_q] + params + [limit, offset],
                            ).fetchall()
                            return {
                                "total": total,
                                "items": [dict(r) for r in rows],
                            }
                        except sqlite3.OperationalError:
                            pass

                    like = f"%{q}%"
                    where.append("(s.name LIKE ? OR s.description LIKE ? OR s.tags LIKE ? OR s.slug LIKE ?)")
                    params.extend([like, like, like, like])

                where_sql = ("WHERE " + " AND ".join(where)) if where else ""
                total = conn.execute(f"SELECT COUNT(*) FROM skills s {where_sql}", params).fetchone()[0]
                rows = conn.execute(
                    f"SELECT s.slug, s.name, s.category, s.source, s.description, s.tags, "
                    f"s.url, s.enabled, s.is_custom, COALESCE(s.is_featured, 0) AS is_featured, "
                    f"COALESCE(s.stars, 0) AS stars, COALESCE(s.repo, '') AS repo "
                    f"FROM skills s {where_sql} "
                    f"ORDER BY is_featured DESC, stars DESC, s.is_custom DESC, s.id ASC LIMIT ? OFFSET ?",
                    params + [limit, offset],
                ).fetchall()
                return {
                    "total": total,
                    "items": [dict(r) for r in rows],
                }
            finally:
                conn.close()

    def get_skill(self, identifier: str) -> Optional[dict]:
        key = (identifier or "").strip()
        if not key:
            return None
        slug = _slugify(key)
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM skills WHERE slug = ? OR lower(name) = lower(?) LIMIT 1",
                    (slug, key),
                ).fetchone()
                if row:
                    return dict(row)
                like_k = f"%{key.lower()}%"
                row_nm = conn.execute(
                    "SELECT * FROM skills WHERE lower(slug) LIKE ? OR lower(name) LIKE ? "
                    "ORDER BY COALESCE(is_featured, 0) DESC, COALESCE(stars, 0) DESC, is_custom DESC LIMIT 1",
                    (like_k, like_k),
                ).fetchone()
                if row_nm:
                    return dict(row_nm)
                row_tag = conn.execute(
                    "SELECT * FROM skills WHERE lower(tags) LIKE ? "
                    "ORDER BY COALESCE(is_featured, 0) DESC, COALESCE(stars, 0) DESC, is_custom DESC LIMIT 1",
                    (like_k,),
                ).fetchone()
                if row_tag:
                    return dict(row_tag)
                res = self.search(key, limit=1)
                if res["items"]:
                    r2 = conn.execute("SELECT * FROM skills WHERE slug = ?", (res["items"][0]["slug"],)).fetchone()
                    return dict(r2) if r2 else None
                return None
            finally:
                conn.close()

    def set_enabled(self, slug: str, enabled: bool) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("UPDATE skills SET enabled = ? WHERE slug = ?", (1 if enabled else 0, slug))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def upsert_skill(
        self,
        slug: str,
        name: str,
        category: str,
        source: str,
        description: str,
        body: str,
        tags: str = "",
        url: str = "",
        is_custom: bool = False,
        write_file: bool = False,
    ) -> dict:
        slug = _slugify(slug or name)
        cat = category if category in CATEGORIES and category != "All" else classify_category(name, description, category)
        now = time.strftime("%Y-%m-%d %H:%M:%S")

        if write_file:
            folder = self.custom_dir / slug
            folder.mkdir(parents=True, exist_ok=True)
            md_txt = (
                f"---\n"
                f"name: {name}\n"
                f"description: {description.replace(chr(10), ' ')}\n"
                f"category: {cat}\n"
                f"source: {source}\n"
                f"tags: {tags}\n"
                f"---\n\n"
                f"{body.strip()}\n"
            )
            (folder / "SKILL.md").write_text(md_txt, encoding="utf-8")

        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO skills (slug, name, category, source, description, tags, body, url, enabled, installed_at, is_custom)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    ON CONFLICT(slug) DO UPDATE SET
                        name=excluded.name,
                        category=excluded.category,
                        source=excluded.source,
                        description=excluded.description,
                        tags=excluded.tags,
                        body=excluded.body,
                        url=excluded.url,
                        enabled=1,
                        is_custom=MAX(skills.is_custom, excluded.is_custom)
                    """,
                    (slug, name, cat, source, description[:600], tags[:300], body, url, now, 1 if is_custom else 0),
                )
                conn.commit()
                return {"slug": slug, "name": name, "category": cat, "source": source}
            finally:
                conn.close()

    def create_skill(self, name: str, category: str, description: str, instructions: str, tags: str = "") -> dict:
        return self.upsert_skill(
            slug=_slugify(name),
            name=name.strip(),
            category=category,
            source="Custom",
            description=description.strip(),
            body=instructions.strip(),
            tags=tags.strip(),
            is_custom=True,
            write_file=True,
        )

    def delete_custom_skill(self, slug: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT is_custom FROM skills WHERE slug = ?", (slug,)).fetchone()
                if not row or not row["is_custom"]:
                    return False
                conn.execute("DELETE FROM skills WHERE slug = ?", (slug,))
                conn.commit()
            finally:
                conn.close()
        folder = self.custom_dir / slug
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
        return True

    def search_marketplace(self, query: str = "", category: str = "All", limit: int = 60) -> list[dict]:
        q = (query or "").strip()
        cat = (category or "All").strip()
        where = []
        params: list = []
        if cat and cat.lower() != "all":
            where.append("category = ?")
            params.append(cat)
        if q:
            like = f"%{q}%"
            where.append("(name LIKE ? OR description LIKE ? OR slug LIKE ?)")
            params.extend([like, like, like])
        wsql = ("WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            conn = self._connect()
            try:
                try:
                    rows = conn.execute(
                        f"SELECT slug, name, category, source, description, url FROM marketplace_catalog {wsql} "
                        f"ORDER BY CASE WHEN lower(name) LIKE '%github%' OR lower(name) LIKE '%browser%' "
                        f"OR lower(name) LIKE '%playwright%' OR lower(name) LIKE '%whatsapp%' "
                        f"OR lower(name) LIKE '%job%' OR lower(name) LIKE '%lead%' "
                        f"OR lower(name) LIKE '%notion%' OR lower(name) LIKE '%obsidian%' "
                        f"OR lower(name) LIKE '%docker%' OR lower(name) LIKE '%n8n%' "
                        f"OR lower(name) LIKE '%research%' OR lower(name) LIKE '%pdf%' "
                        f"OR lower(name) LIKE '%firecrawl%' OR lower(name) LIKE '%markitdown%' THEN 0 ELSE 1 END ASC, "
                        f"CASE WHEN substr(slug, 1, 1) BETWEEN '0' AND '9' THEN 1 ELSE 0 END ASC, name ASC LIMIT ?",
                        params + [int(limit)],
                    ).fetchall()
                except Exception:
                    rows = conn.execute(
                        f"SELECT slug, name, category, source, description, url FROM marketplace_catalog {wsql} LIMIT ?",
                        params + [int(limit)],
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def install_by_query(
        self,
        query: str = "",
        source_url: str = "",
        logger: Optional[Callable[[str], None]] = None,
    ) -> dict:
        """Install & enable a skill by name, keyword, owner/repo, or URL (for AI voice/chat install)."""
        log = logger or (lambda _m: None)
        src = (source_url or "").strip()
        q = (query or "").strip()

        # 1. Direct URL, GitHub owner/repo, or explicit file/folder path
        target_src = src or q
        if re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", target_src) and not os.path.exists(target_src):
            gh_url = f"https://github.com/{target_src}"
            cnt, msg = self.import_from_source(gh_url, logger=log)
            if cnt > 0:
                return {"ok": True, "status": "imported_github", "count": cnt, "message": msg}

        looks_like_path = (
            bool(src and os.path.exists(src))
            or target_src.startswith((".", "/", "\\"))
            or bool(re.match(r"^[A-Za-z]:[/\\]", target_src))
            or (("/" in target_src or "\\" in target_src) and os.path.exists(target_src))
        )
        if target_src.startswith(("http://", "https://")) or (target_src.lower().endswith((".md", ".zip")) and os.path.exists(target_src)) or looks_like_path:
            cnt, msg = self.import_from_source(target_src, logger=log)
            return {"ok": cnt > 0, "status": "imported_source" if cnt > 0 else "failed", "count": cnt, "message": msg}

        if not q:
            return {"ok": False, "status": "missing_query", "count": 0, "message": "Specify which skill or GitHub repo to install."}

        # 2. Match curated/installed skills first (prioritizes famous GitHub & viral skills)
        sk = self.get_skill(q)
        if sk and (sk.get("is_featured") or sk["slug"] == _slugify(q) or q.lower() in sk["name"].lower() or q.lower() in (sk.get("tags") or "").lower()):
            self.set_enabled(sk["slug"], True)
            self.upsert_skill(
                slug=sk["slug"],
                name=sk["name"],
                category=sk["category"],
                source=sk["source"],
                description=sk["description"],
                body=sk["body"],
                tags=sk.get("tags", ""),
                url=sk.get("url", ""),
                is_custom=True,
                write_file=True,
            )
            return {
                "ok": True,
                "status": "installed_and_enabled",
                "count": 1,
                "skill": self.get_skill(sk["slug"]),
                "message": f"Installed and activated '{sk['name']}' ({sk['source']}).",
            }

        # 3. Search OpenClaw Marketplace Catalog and install from there
        mkt = self.search_marketplace(q, limit=5)
        if mkt:
            entry = mkt[0]
            imported = 0
            msg = ""
            try:
                imported, msg = self.import_from_source(entry["url"], logger=log)
            except Exception as exc:
                msg = str(exc)
            if imported == 0:
                # Offline/rate-limited fallback: materialize catalog entry cleanly as local SKILL.md
                body = (
                    f"# {entry['name']} ({entry['source']})\n\n"
                    f"Category: {entry['category']}\n"
                    f"Catalog URL: {entry['url']}\n\n"
                    f"## Purpose\n{entry['description']}\n\n"
                    f"## Execution Workflow\n"
                    f"Use SHAVIS tools (`web_search`, `run_command`, `file_processor`, or related plugins) "
                    f"to apply `{entry['name']}` cleanly for the user's request."
                )
                self.upsert_skill(
                    slug=entry["slug"],
                    name=entry["name"],
                    category=entry["category"],
                    source=entry["source"] or "OpenClaw",
                    description=entry["description"],
                    body=body,
                    url=entry["url"],
                    is_custom=True,
                    write_file=True,
                )
                imported = 1
            sk_installed = self.get_skill(entry["slug"])
            return {
                "ok": True,
                "status": "installed_from_marketplace",
                "count": imported,
                "skill": sk_installed,
                "message": f"Installed '{entry['name']}' from OpenClaw Store.",
            }

        # 4. General fuzzy fallback across all 3,700+ installed skills
        res = self.search(q, limit=3)
        if res["items"]:
            top = res["items"][0]
            self.set_enabled(top["slug"], True)
            sk_top = self.get_skill(top["slug"])
            return {
                "ok": True,
                "status": "enabled_existing",
                "count": 1,
                "skill": sk_top,
                "message": f"Enabled matching skill '{top['name']}' ({top['source']}).",
            }

        return {
            "ok": False,
            "status": "not_found",
            "count": 0,
            "message": f"No skill matched '{q}'. Provide a GitHub repo URL (https://github.com/owner/repo) or describe what you want and I can create a custom skill.",
        }

    def _import_markdown_file(self, md_path: Path, source_label: str = "Imported") -> dict:
        raw = md_path.read_text(encoding="utf-8", errors="ignore")
        fallback = md_path.parent.name if md_path.name.upper() == "SKILL.MD" else md_path.stem
        parsed = parse_skill_markdown(raw, fallback_name=fallback)
        src = parsed["source"] or source_label
        cat = parsed["category"] or classify_category(parsed["name"], parsed["description"], str(md_path))
        return self.upsert_skill(
            slug=_slugify(parsed["name"]),
            name=parsed["name"],
            category=cat,
            source=src,
            description=parsed["description"],
            body=parsed["body"],
            tags=parsed["tags"],
            is_custom=True,
            write_file=True,
        )

    def import_from_source(self, source: str, logger: Optional[Callable[[str], None]] = None) -> tuple[int, str]:
        """Import one or many SKILL.md skills from a local file/folder/zip or GitHub/raw URL."""
        log = logger or (lambda _m: None)
        src = (source or "").strip().strip('"').strip("'")
        if not src:
            return 0, "No skill source path or URL provided."

        # 1. URL import (GitHub repo, tree path, blob/raw .md, or clawskills.sh)
        if src.startswith(("http://", "https://")):
            import requests

            # Convert GitHub blob URL to raw URL
            if "github.com/" in src and "/blob/" in src:
                src = src.replace("github.com/", "raw.githubusercontent.com/").replace("/blob/", "/")

            if src.endswith(".md") or "raw.githubusercontent.com/" in src:
                log(f"Downloading skill markdown from {src}...")
                r = requests.get(src, timeout=20)
                r.raise_for_status()
                parsed = parse_skill_markdown(r.text, fallback_name=Path(src.split("?")[0]).parent.name or "web-skill")
                cat = parsed["category"] or classify_category(parsed["name"], parsed["description"])
                self.upsert_skill(
                    slug=_slugify(parsed["name"]),
                    name=parsed["name"],
                    category=cat,
                    source=parsed["source"] or ("OpenClaw" if "openclaw" in src.lower() else "GitHub"),
                    description=parsed["description"],
                    body=parsed["body"],
                    tags=parsed["tags"],
                    url=src,
                    is_custom=True,
                    write_file=True,
                )
                return 1, f"Imported skill '{parsed['name']}' from URL."

            if "github.com/" in src:
                # Parse owner/repo and optional subpath (/tree/branch/subpath)
                m = re.match(r"https?://github\.com/([^/]+)/([^/#?]+?)(?:\.git)?(?:/tree/([^/]+)(?:/(.*))?)?/?$", src)
                if not m:
                    return 0, "Unrecognized GitHub repository URL."
                owner, repo, branch, subpath = m.group(1), m.group(2), m.group(3), m.group(4) or ""
                source_tag = "Anthropic" if owner.lower() == "anthropics" else ("OpenClaw" if "openclaw" in repo.lower() else "GitHub")
                with tempfile.TemporaryDirectory() as td:
                    td_path = Path(td)
                    branches = [branch] if branch else ["main", "master"]
                    zip_bytes = None
                    for br in branches:
                        arch_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{br}.zip"
                        log(f"Downloading {owner}/{repo} ({br})...")
                        resp = requests.get(arch_url, timeout=45)
                        if resp.status_code == 200:
                            zip_bytes = resp.content
                            break
                    if not zip_bytes:
                        return 0, f"Could not download archive from {src}."
                    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                        zf.extractall(td_path)
                    scan_root = td_path
                    if subpath:
                        for cand in td_path.glob(f"*/{subpath}"):
                            if cand.is_dir():
                                scan_root = cand
                                break
                    count = 0
                    for md in scan_root.rglob("SKILL.md"):
                        try:
                            self._import_markdown_file(md, source_label=source_tag)
                            count += 1
                        except Exception:
                            pass
                    if count == 0:
                        for md in scan_root.rglob("*.md"):
                            if md.name.lower() in ("readme.md", "contributing.md", "license.md", "changelog.md"):
                                continue
                            try:
                                self._import_markdown_file(md, source_label=source_tag)
                                count += 1
                            except Exception:
                                pass
                    return count, f"Imported {count} skill(s) from {owner}/{repo}."

            # Generic webpage / clawskills.sh page fallback
            log(f"Fetching {src}...")
            r = requests.get(src, timeout=20, headers={"User-Agent": "SHAVIS/1.0"})
            r.raise_for_status()
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(r.text, "html.parser")
            title = (soup.title.string if soup.title and soup.title.string else "Imported Skill").split("|")[0].strip()
            for tag in soup(["script", "style", "nav", "footer"]):
                tag.decompose()
            body = "\n".join(ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip())[:8000]
            src_tag = "OpenClaw" if ("claw" in src.lower()) else "Web"
            self.upsert_skill(
                slug=_slugify(title),
                name=title,
                category=classify_category(title, body[:400]),
                source=src_tag,
                description=body[:240],
                body=body,
                url=src,
                is_custom=True,
                write_file=True,
            )
            return 1, f"Imported '{title}' from {src_tag}."

        # 2. Local filesystem import (.md, .zip, or directory)
        p = Path(src).expanduser()
        if not p.exists():
            return 0, f"Path not found: {src}"

        if p.is_file() and p.suffix.lower() == ".md":
            rec = self._import_markdown_file(p, source_label="Local")
            return 1, f"Imported skill '{rec['name']}'."

        if p.is_file() and p.suffix.lower() == ".zip":
            count = 0
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(p, "r") as zf:
                    zf.extractall(td)
                for md in Path(td).rglob("SKILL.md"):
                    try:
                        self._import_markdown_file(md, source_label="ZIP Import")
                        count += 1
                    except Exception:
                        pass
            return count, f"Imported {count} skill(s) from archive {p.name}."

        if p.is_dir():
            count = 0
            for md in p.rglob("SKILL.md"):
                try:
                    self._import_markdown_file(md, source_label="Local Folder")
                    count += 1
                except Exception:
                    pass
            if count == 0:
                for md in p.rglob("*.md"):
                    if md.name.lower() in ("readme.md", "contributing.md", "license.md"):
                        continue
                    try:
                        self._import_markdown_file(md, source_label="Local Folder")
                        count += 1
                    except Exception:
                        pass
            return count, f"Imported {count} skill(s) from folder {p.name}."

        return 0, "Unsupported file type. Provide a SKILL.md, .zip, folder, or GitHub URL."


_ENGINE: Optional[SkillEngine] = None
_ENGINE_LOCK = threading.Lock()


def get_engine() -> SkillEngine:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = SkillEngine()
        return _ENGINE
