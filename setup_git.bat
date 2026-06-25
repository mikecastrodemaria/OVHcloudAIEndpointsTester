@echo off
REM One-shot git setup + push to GitHub. Run this on YOUR machine.
cd /d "%~dp0"
set REMOTE=https://github.com/mikecastrodemaria/OVHcloudAIEndpointsTester.git

if exist ".git\index.lock" del /f /q ".git\index.lock"
if not exist .git git init

git remote | findstr /b "origin" >nul && (git remote set-url origin %REMOTE%) || (git remote add origin %REMOTE%)

git add -A
git commit -m "OVHcloud AI Endpoints Toolkit: client, CLI, Streamlit app, Ollama server, usage tracking, batch"
git branch -M main
git push -u origin main
echo.
echo Done. Pushed to %REMOTE%
