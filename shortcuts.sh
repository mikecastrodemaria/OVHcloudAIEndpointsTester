#!/usr/bin/env bash
# Add the claude-local and codex-local commands (and, on macOS, their apps).
# Usage: ./shortcuts.sh [--model ovh/NAME]   install, or change the model
#        ./shortcuts.sh --uninstall          remove everything
set -e
here="$(cd "$(dirname "$0")" && pwd)"
model="ovh/gpt-oss-120b"
uninstall=""
while [ $# -gt 0 ]; do
  case "$1" in
    --model) model="${2:-}"; shift 2 || { echo "--model needs a name" >&2; exit 2; } ;;
    --uninstall) uninstall=1; shift ;;
    *) sed -n '2,4p' "$0"; exit 2 ;;
  esac
done
if ! printf '%s' "$model" | grep -Eq '^ovh/[A-Za-z0-9._-]+$'; then
  echo "The model must look like ovh/gpt-oss-120b" >&2; exit 2
fi

system="$(uname -s)"
case "${SHELL:-}" in
  */zsh) rc="$HOME/.zshrc" ;;
  *) if [ "$system" = Darwin ]; then rc="$HOME/.bash_profile"; else rc="$HOME/.bashrc"; fi ;;
esac
apps_dir="/Applications"
[ -w "$apps_dir" ] || apps_dir="$HOME/Applications"

# Remove our previous block, keeping the rest of the file as it is.
if [ -f "$rc" ] && grep -q '^# >>> ovh-shortcuts >>>$' "$rc"; then
  tmp="$(mktemp)"
  sed '/^# >>> ovh-shortcuts >>>$/,/^# <<< ovh-shortcuts <<<$/d' "$rc" > "$tmp"
  cat "$tmp" > "$rc"
  rm -f "$tmp"
fi

if [ -n "$uninstall" ]; then
  if [ "$system" = Darwin ]; then rm -rf "$apps_dir/claude-local.app" "$apps_dir/codex-local.app"; fi
  echo "Shortcuts removed. Open a new terminal."
  exit 0
fi

# Start our block on its own line.
if [ -s "$rc" ] && [ -n "$(tail -c 1 "$rc")" ]; then echo >> "$rc"; fi
launcher="$(printf '%q' "$here/launch.sh")"
{
  echo '# >>> ovh-shortcuts >>>'
  for app in claude codex; do
    printf 'alias %s-local=%q\n' "$app" "$launcher $app --model $model --"
  done
  echo '# <<< ovh-shortcuts <<<'
} >> "$rc"
echo "Commands claude-local and codex-local added to $rc"

if [ "$system" = Darwin ]; then
  mkdir -p "$apps_dir"
  for app in claude codex; do
    osacompile -o "$apps_dir/$app-local.app" <<EOF
try
    set projectFolder to POSIX path of (choose folder with prompt "Project to open with $app-local:")
on error number -128
    return
end try
tell application "Terminal"
    activate
    do script "cd " & quoted form of projectFolder & " && " & quoted form of "$here/launch.sh" & " $app --model $model"
end tell
EOF
  done
  echo "Apps claude-local and codex-local added to $apps_dir"
fi

# Point out what would stop the apps from starting.
command -v ollama >/dev/null || echo "! Ollama is missing: https://ollama.com/download"
command -v python3 >/dev/null || echo "! Python 3.9+ is missing: https://www.python.org/downloads/"
for app in claude codex; do
  if ! command -v "$app" >/dev/null; then
    echo "! $app is not installed."
  elif ! "$app" --version >/dev/null 2>&1; then
    echo "! $app is installed but does not start. See Troubleshooting in README.md."
  fi
done
echo "Open a new terminal, go to your project and run: claude-local"
