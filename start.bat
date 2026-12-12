@echo off
rem Starts the library server without VS Code (for Claude Code or bulk ingestion).
rem VS Code starts and stops it by itself, so you rarely need this.
cd /d "%~dp0"
start "Research library server" /min "%~dp0.venv\Scripts\python.exe" -m rlib.server
echo Server starting on the port in config.toml (8765 by default). In the full version the models take about 20 s.
