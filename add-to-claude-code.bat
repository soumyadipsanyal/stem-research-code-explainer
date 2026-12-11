@echo off
rem Registers the library as an MCP server for Claude Code (all projects).
rem Same as running:  .venv\Scripts\python -m rlib claude-code
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m rlib claude-code
pause
