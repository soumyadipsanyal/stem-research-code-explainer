@echo off
rem Asks the server to shut down (it also stops the Ollama copy it started).
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m rlib stop
