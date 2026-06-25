#!/usr/bin/env bash
# One-shot git setup + push to GitHub. Run this on YOUR machine.
set -e
cd "$(dirname "$0")"

REMOTE="https://github.com/mikecastrodemaria/OVHcloudAIEndpointsTester.git"

# Clear any leftover lock from a partial init done elsewhere.
rm -f .git/index.lock 2>/dev/null || true

if [ ! -d .git ]; then
  git init
fi

# Configure the remote (idempotent).
if git remote | grep -q '^origin$'; then
  git remote set-url origin "$REMOTE"
else
  git remote add origin "$REMOTE"
fi

git add -A
git commit -m "OVHcloud AI Endpoints Toolkit: client, CLI, Streamlit app, Ollama server, usage tracking, batch"
git branch -M main
git push -u origin main

echo
echo "Done. Pushed to $REMOTE"
