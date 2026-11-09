@echo off
rem CLI entry point: pf.bat [args...]  ->  tools\entry.py [args...]
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
) else (
  set "PY=python"
)

"%PY%" tools\entry.py %*
endlocal
