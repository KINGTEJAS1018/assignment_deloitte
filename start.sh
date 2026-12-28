#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

echo "==> 1/3 Checking Backend virtual environment..."
cd "$ROOT/Backend"
if [ ! -x ".venv/bin/python" ]; then
  python3 -m venv .venv
  .venv/bin/pip install -e ".[dev]"
fi
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created Backend/.env from .env.example — check ASSISTANT_API_TOKEN."
fi

echo "==> 2/3 Building Frontend (frontend/dist)..."
cd "$ROOT/frontend"
if [ ! -d "node_modules" ]; then
  npm install
fi
npm run build

echo "==> 3/3 Starting Lumi at http://127.0.0.1:8000 ..."
cd "$ROOT/Backend"
PYTHONPATH=src .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
