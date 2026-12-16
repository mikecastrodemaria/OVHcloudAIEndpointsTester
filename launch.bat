@echo off
REM Launch a coding app (Claude Code, Codex...) on OVH models, through Ollama.
REM Usage: launch.bat [app] [--model ovh/NAME] [-- app arguments]
setlocal
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
if exist "%~dp0.venv\Scripts\python.exe" set PY="%~dp0.venv\Scripts\python.exe"
%PY% "%~dp0ovh_bridge.py" launch %*
if errorlevel 1 pause
