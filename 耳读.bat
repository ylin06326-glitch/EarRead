@echo off
cd /d "%~dp0pc-tools"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Environment not found. Please run install_env.ps1 first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "earread_gui.py"
exit /b 0
