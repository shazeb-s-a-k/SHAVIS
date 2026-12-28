# S.H.A.V.I.S. - Production Deployment & Operations Guide

This guide details how to run, package, deploy, and distribute **SHAVIS (Super Human Advanced Voice and Intelligent System)** across Windows desktop, web hosting, and standalone bundles.

---

## 1. Quick Start (Windows Desktop)

### Prerequisites
- Windows 10 or 11 (64-bit)
- Python 3.11 to 3.14 (with `Add Python to PATH` enabled during source installation; not required for `SHAVIS-Setup-x64.exe` or portable ZIP)
- Working Microphone & Speakers / Audio output
- Hardware telemetry works out-of-the-box on **AMD Radeon, Intel, and NVIDIA** GPUs (no dedicated GPU required)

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

1. **1-Click Windows Installer**: Download `SHAVIS-Setup-x64.exe` from [GitHub Releases](https://github.com/shazeb-s-a-k/SHAVIS/releases) for guided or `--silent` installation with Start Menu, Desktop shortcuts, and built-in uninstaller.
2. **Portable Bundle**: Download `SHAVIS-Windows-x64.zip`, extract, and launch `SHAVIS.exe` directly (also includes `setup.exe` inside the portable folder).
3. **1-Click Repo Launcher**: Double-click `SHAVIS.exe` in the repository folder when `dist/SHAVIS` is built locally.

---

## 5. Local LLM & Offline GPU Inference (Optional)

SHAVIS natively supports both cloud intelligence (Gemini Live) and offline local neural networks:
- **Ollama**: Install [Ollama](https://ollama.ai) and run `ollama run llama3.2:1b` or `ollama run mistral`.
- **vLLM / llama.cpp**: Set your local endpoint in `config/system.json`.

---

## 6. Distribution & Launch Files Overview

```
SHAVIS/
├── SHAVIS-Setup-x64.exe  # 1-Click Windows Installer
├── SHAVIS.exe            # Standalone desktop executable / launcher
├── setup.bat / setup.py  # Automated source environment setup
├── start.bat             # Launch runtime from source
├── deploy_push.bat       # One-click Git sync utility
└── website/              # Vercel web companion
```
