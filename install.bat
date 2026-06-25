@echo off
REM Installation : cree un environnement virtuel et installe les dependances.
cd /d "%~dp0"

echo Creation de l'environnement virtuel (.venv)...
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip >nul
echo Installation des dependances...
.venv\Scripts\pip.exe install -r requirements.txt

if not exist .env (
  copy .env.example .env >nul
  echo Fichier .env cree : ouvrez-le et collez votre token.
)

echo Termine. Lancez start.bat (web) ou ovh.bat (CLI).
pause
