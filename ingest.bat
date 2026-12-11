@echo off
rem Drag PDFs or folders onto this file to add them. With nothing dropped, ingests library\inbox.
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -m rlib ingest %*
pause
