#!/usr/bin/env bash
cd "$(dirname "$0")"
echo "============================================="
echo "Installing S.H.A.V.I.S. Dependencies (macOS)"
echo "============================================="
echo ""

if [ ! -d ".venv" ]; then
    echo "Creating Virtual Environment..."
    python3 -m venv .venv
fi

echo "Activating Virtual Environment..."
source .venv/bin/activate

echo "Installing requirements..."
python3 -m pip install --upgrade pip
pip install -r requirements.txt

echo "Setup Complete! You can now run start.command"
