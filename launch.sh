#!/usr/bin/env bash
# Launch a coding app (Claude Code, Codex...) on OVH models, through Ollama.
# Usage: ./launch.sh [app] [--model ovh/NAME] [-- app arguments]
here="$(cd "$(dirname "$0")" && pwd)"
python="$here/.venv/bin/python"
[ -x "$python" ] || python=python3
exec "$python" "$here/ovh_bridge.py" launch "$@"
