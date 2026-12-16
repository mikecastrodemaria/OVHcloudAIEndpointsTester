@echo off
REM Add the claude-local and codex-local commands and Start menu icons.
REM Usage: shortcuts.bat [-Model ovh/NAME]   or   shortcuts.bat -Uninstall
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0shortcuts.ps1" %*
pause
