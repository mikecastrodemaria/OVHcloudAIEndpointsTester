@echo off
REM Start the Ollama-compatible local server (default port 11434).
cd /d "%~dp0"
if exist .env (
  for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
    echo %%a| findstr /b "#" >nul || set "%%a=%%b"
  )
)
if not exist .venv (
  echo Environment missing. Run install.bat first
  exit /b 1
)
.venv\Scripts\python.exe ollama_server.py %*
