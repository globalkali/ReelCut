@echo off
cd /d "%~dp0"
echo Starting Clipper Dashboard at http://127.0.0.1:8000 ...
start "" http://127.0.0.1:8000
".venv\Scripts\python.exe" -m clipper.server
pause
