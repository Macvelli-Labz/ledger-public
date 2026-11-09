@echo off
rem Launch the ledger dashboard on 127.0.0.1:8002 (localhost only).
setlocal
cd /d "%~dp0"

if not defined PF_DB set PF_DB=data/personal.db

if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
) else (
  set "PY=python"
)

"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8002
endlocal
