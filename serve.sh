#!/usr/bin/env bash
# Start the Ollama-compatible local server (default port 11434).
set -e
cd "$(dirname "$0")"
if [ -f .env ]; then set -a; . ./.env; set +a; fi
if [ ! -d .venv ]; then echo "Environment missing. Run ./install.sh first"; exit 1; fi
exec .venv/bin/python ollama_server.py "$@"
