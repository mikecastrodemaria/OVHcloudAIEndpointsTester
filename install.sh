#!/usr/bin/env bash
# Installation : cree un environnement virtuel et installe les dependances.
set -e
cd "$(dirname "$0")"

echo "Creation de l'environnement virtuel (.venv)..."
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip >/dev/null
echo "Installation des dependances..."
.venv/bin/pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Fichier .env cree : ouvrez-le et collez votre token."
fi

echo "Termine. Lancez ./start.sh (web) ou ./ovh.sh (CLI)."
