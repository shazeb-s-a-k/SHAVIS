# S.H.A.V.I.S. - Production Deployment & Operations Guide

This guide details how to run, package, deploy, and distribute **SHAVIS (Super Human Advanced Voice and Intelligent System)** across Windows desktop, web hosting, and standalone bundles.

---

## 1. Quick Start (Windows Desktop)

### Prerequisites
- Windows 10 or 11 (64-bit)
- Python 3.10 to 3.12 (with `Add Python to PATH` enabled during installation)
- Working Microphone & Speakers / Audio output
- Optional: Dedicated NVIDIA GPU (for local NVML hardware acceleration & local models)

### One-Click Launch
1. Double-click `setup.bat` — automatically provisions `.venv`, upgrades pip, and installs all pinned dependencies.
2. Double-click `start.bat` — activates `.venv` and starts the holographic HUD interface with wake-word detection.

---

## 2. Git & GitHub Repository Synchronization

The SHAVIS codebase is configured to sync with the primary GitHub repository:
- **Repository URL**: `https://github.com/shazeb-s-a-k/SHAVIS.git`
- **Main Branch**: `main`

### To Push Updates:
Double-click `deploy_push.bat` (or run `./deploy_push.ps1` in PowerShell).
The script will:
1. Verify git branch is set to `main`.
2. Stage all modifications (`git add -A`).
3. Prompt for an optional commit message.
4. Execute `git push -u origin main`.

*(Note: On first push, Git Credential Manager will open a browser window to authenticate with GitHub).*

---

## 3. Web Companion & Marketing Site Deployment (Vercel)

SHAVIS includes a sleek holographic marketing website and dashboard in the `website/` directory.

### Deploying to Vercel:
1. Install Vercel CLI (or connect GitHub to vercel.com):
   ```bash
   npm install -g vercel
   ```
2. In the `website/` folder (or repository root):
   ```bash
   cd website
   vercel --prod
   ```
3. Your web portal is instantly live on `https://shavis.vercel.app` (or custom domain).

---

## 4. Standalone Windows Executable (.exe) & GitHub Releases

For end-users who do not want to install Python, SHAVIS is distributed as a standalone Windows app:

1. **Pre-built Release**: Download `SHAVIS-Windows-x64.zip` or `SHAVIS.exe` directly from the [GitHub Releases](https://github.com/shazeb-s-a-k/SHAVIS/releases) page.
2. **Instant 1-Click Launch**: Double-click `SHAVIS.exe` directly in the root folder to start immediately.
3. No environment configuration or deep directory searching required!

---

## 5. Local LLM & Offline GPU Inference (Optional)

SHAVIS natively supports both cloud intelligence (Gemini Live) and offline local neural networks:
- **Ollama**: Install [Ollama](https://ollama.ai) and run `ollama run llama3.2:1b` or `ollama run mistral`.
- **vLLM / llama.cpp**: Set your local endpoint in `config/system.json`.

---

## 6. Architecture & Directory Overview

```
SHAVIS/
├── actions/          # System automation, shell commands, hotkeys, process monitoring
├── config/           # App configuration, profiles, system settings
├── core/             # AI core, audio capture, Gemini Live streaming, speech synthesis
├── dashboard/        # HUD widgets, telemetry graphs, diagnostic panels
├── memory/           # Persistent conversational memory, facts vector store
├── models/           # Local models, vision weights, face meshes
├── plugins/          # Extensible plugin system (19 advanced plugins)
├── website/          # Vercel deployment web companion
├── main.py           # Application entry point and orchestrator
├── ui.py             # Holographic HUD canvas, PyQt6 multi-threaded UI
├── SHAVIS.exe        # 1-Click standalone desktop executable
├── setup.bat         # Automated environment provisioner
├── start.bat         # One-click runtime launcher
└── deploy_push.bat   # One-click Git push utility
```
