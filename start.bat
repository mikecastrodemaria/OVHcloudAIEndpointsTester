@echo off
REM Lance l'interface web Streamlit.
cd /d "%~dp0"

REM Charge le token depuis .env s'il existe.
if exist .env (
  for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
    echo %%a| findstr /b "#" >nul || set "%%a=%%b"
  )
)

if not exist .venv (
  echo Environnement absent. Lancez d'abord install.bat
  exit /b 1
)

.venv\Scripts\streamlit.exe run app.py
