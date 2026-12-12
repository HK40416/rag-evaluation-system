@echo off
chcp 65001 >nul
rem One-click start: opens browser, starts server in background if needed
start "" "D:\ai-eval-platform\.venv\Scripts\pythonw.exe" "D:\ai-eval-platform\start_platform.py"
