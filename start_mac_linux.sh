#!/usr/bin/env bash
set -e

echo "============================================================"
echo "  CampusSphere Setup & Launcher (macOS / Linux)"
echo "============================================================"

if [ ! -d "venv" ]; then
  echo "[1/3] Creating virtual environment..."
  python3 -m venv venv
  echo "[2/3] Installing dependencies..."
  ./venv/bin/python -m pip install --upgrade pip >/dev/null
  ./venv/bin/pip install -r requirements.txt
else
  echo "[OK] Virtual environment already exists."
fi

echo "[3/3] Starting CampusSphere at http://127.0.0.1:8000 ..."
./venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
