# Add the claude-local and codex-local commands and their Start menu icons.
# Usage: shortcuts.bat [-Model ovh/NAME]   install, or change the model
#        shortcuts.bat -Uninstall          remove everything
param(
    [ValidatePattern('^ovh/[A-Za-z0-9._-]+$')][string]$Model = 'ovh/gpt-oss-120b',
    [switch]$Uninstall,
    # Used by the Start menu icons: ask for a folder, then start the app in it.
    [ValidateSet('claude', 'codex')][string]$Open,
    [string[]]$Profiles,
    [string]$StartMenu = [Environment]::GetFolderPath('Programs')
)
$ErrorActionPreference = 'Stop'
$launcher = Join-Path $PSScriptRoot 'launch.bat'

if ($Open) {
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = "Project to open with $Open-local"
    if ($dialog.ShowDialog() -eq 'OK') {
        Set-Location -LiteralPath $dialog.SelectedPath
        & $launcher $Open --model $Model
    }
    exit
}

# Windows PowerShell and PowerShell 7 each have their own profile.
if (-not $Profiles) {
    $Profiles = foreach ($shell in 'powershell', 'pwsh') {
        if (Get-Command $shell -ErrorAction SilentlyContinue) { & $shell -NoProfile -Command '$PROFILE' }
    }
}

# Accents as [char]N: the two PowerShell versions read profiles in different encodings.
$quoted = [regex]::Replace($launcher.Replace("'", "''"), '[^\x00-\x7F]', { param($m) "'+[char]$([int][char]$m.Value)+'" })
$block = @(
    '# >>> ovh-shortcuts >>>'
    "function claude-local { & ('$quoted') claude --model $Model -- @args }"
    "function codex-local { & ('$quoted') codex --model $Model -- @args }"
    '# <<< ovh-shortcuts <<<'
) -join "`r`n"

# Latin-1 maps every byte to one character, so the user's own text is kept as is.
$latin1 = [Text.Encoding]::GetEncoding(28591)
foreach ($path in $Profiles) {
    $text = ''
    if (Test-Path -LiteralPath $path) { $text = $latin1.GetString([IO.File]::ReadAllBytes($path)) }
    elseif ($Uninstall) { continue }
    $text = $text -replace '(?s)# >>> ovh-shortcuts >>>.*?# <<< ovh-shortcuts <<<(\r?\n)?', ''
    if (-not $Uninstall) {
        if ($text -and -not $text.EndsWith("`n")) { $text += "`r`n" }
        $text += $block + "`r`n"
        New-Item -ItemType Directory -Force (Split-Path $path) | Out-Null
        Write-Host "Commands claude-local and codex-local added to $path"
    }
    [IO.File]::WriteAllBytes($path, $latin1.GetBytes($text))
}

foreach ($app in 'claude', 'codex') {
    $link = Join-Path $StartMenu "$app-local.lnk"
    if ($Uninstall) {
        if (Test-Path -LiteralPath $link) { Remove-Item -LiteralPath $link }
        continue
    }
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
    $shortcut.TargetPath = (Get-Command powershell).Source
    $shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Open $app -Model $Model"
    $shortcut.Description = "$app on OVH models"
    $shortcut.Save()
}
if ($Uninstall) { Write-Host 'Shortcuts removed. Open a new terminal.'; exit }
Write-Host 'Icons claude-local and codex-local added to the Start menu'

# Point out what would stop the commands from starting.
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Write-Host '! Ollama is missing: https://ollama.com/download' }
foreach ($app in 'claude', 'codex') {
    if (-not (Get-Command $app -ErrorAction SilentlyContinue)) { Write-Host "! $app is not installed."; continue }
    $works = $false
    try { & $app --version *> $null; $works = $LASTEXITCODE -eq 0 } catch { }
    if (-not $works) { Write-Host "! $app is installed but does not start. See Troubleshooting in README.md." }
}
$policy = & powershell -NoProfile -Command 'Get-ExecutionPolicy -Scope CurrentUser; Get-ExecutionPolicy -Scope LocalMachine'
if (-not ($policy -match 'RemoteSigned|Unrestricted|Bypass')) {
    Write-Host '! PowerShell may refuse to load the commands. If so, run once:'
    Write-Host '  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned'
}
Write-Host 'Open a new terminal, go to your project and run: claude-local'
