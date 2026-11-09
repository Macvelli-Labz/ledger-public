#!/usr/bin/env bash
# Launch the ledger dashboard on 127.0.0.1:8002 (localhost only).
set -euo pipefail
cd "$(dirname "$0")"

: "${PF_DB:=data/personal.db}"
export PF_DB

if [ -x .venv/bin/python ]; then
  PY=.venv/bin/python
elif [ -x .venv/Scripts/python.exe ]; then
  PY=.venv/Scripts/python.exe
else
  PY=python3
fi

exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8002
