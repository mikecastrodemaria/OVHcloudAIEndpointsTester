#!/usr/bin/env bash
# Lance l'interface web Streamlit.
set -e
cd "$(dirname "$0")"

# Charge le token depuis .env s'il existe.
if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

if [ ! -d .venv ]; then
  echo "Environnement absent. Lancez d'abord ./install.sh"
  exit 1
fi

exec .venv/bin/streamlit run app.py
