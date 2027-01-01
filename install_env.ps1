# EarRead · PC environment installer (Windows)
# Usage: right-click -> Run with PowerShell, or:
#   pwsh -ExecutionPolicy Bypass -File .\install_env.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$tools = Join-Path $root 'pc-tools'
Set-Location -LiteralPath $tools

Write-Host '[1/3] Creating Python virtual environment...'
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
}
$py = Join-Path $tools '.venv\Scripts\python.exe'
& $py -m pip install -U pip
& $py -m pip install -r requirements.txt

Write-Host '[2/3] Checking external tools (adb / ffmpeg)...'
$adb = Get-Command adb -ErrorAction SilentlyContinue
if (-not $adb) {
    Write-Host '  adb not found: install Android platform-tools and add it to PATH.'
}
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ff) {
    Write-Host '  ffmpeg not found: install it first, e.g. winget install Gyan.FFmpeg'
}

Write-Host '[3/3] Preparing local config...'
$cfg = Join-Path $tools 'config.json'
$example = Join-Path $tools 'config.example.json'
if (-not (Test-Path -LiteralPath $cfg)) {
    Copy-Item -LiteralPath $example -Destination $cfg
    Write-Host '  Created pc-tools\config.json from config.example.json.'
    Write-Host '  Open the app -> API Settings, or edit config.json to add your own API key.'
} else {
    Write-Host '  pc-tools\config.json already exists; left untouched.'
}

Write-Host ''
Write-Host 'Done. Double-click "耳读.bat" in the project root to start.'
Read-Host 'Press Enter to exit'
