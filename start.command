#!/usr/bin/env bash
cd "$(dirname "$0")"
echo "Starting S.H.A.V.I.S. AI Assistant..."
if [ -f ".venv/bin/activate" ]; then
    source .venv/bin/activate
else
    echo "WARNING: Virtual environment not found. Please run setup.command first."
fi
python3 main.py
