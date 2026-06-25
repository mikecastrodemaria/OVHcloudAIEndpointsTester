@echo off
REM Wrapper CLI : transmet tous les arguments a cli.py.
REM Exemples :
REM   ovh.bat models
REM   ovh.bat image "un chat astronaute, 4k" -o chat.png
REM   ovh.bat chat "Explique la photosynthese en une phrase."
cd /d "%~dp0"

if exist .env (
  for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
    echo %%a| findstr /b "#" >nul || set "%%a=%%b"
  )
)

if not exist .venv (
  echo Environnement absent. Lancez d'abord install.bat
  exit /b 1
)

.venv\Scripts\python.exe cli.py %*
