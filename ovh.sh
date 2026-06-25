#!/usr/bin/env bash
# Wrapper CLI : transmet tous les arguments a cli.py.
# Exemples :
#   ./ovh.sh models
#   ./ovh.sh image "un chat astronaute, 4k" -o chat.png
#   ./ovh.sh chat "Explique la photosynthese en une phrase."
set -e
cd "$(dirname "$0")"

if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

if [ ! -d .venv ]; then
  echo "Environnement absent. Lancez d'abord ./install.sh"
  exit 1
fi

exec .venv/bin/python cli.py "$@"
