@echo off
rem Starts the library server without VS Code (for Claude Code or bulk ingestion).
rem VS Code starts and stops it by itself, so you rarely need this.
cd /d "%~dp0"
start "Research library server" /min "%~dp0.venv\Scripts\python.exe" -m rlib.server
echo Server starting on http://127.0.0.1:8765 (models take about 20 s to load).
