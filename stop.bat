@echo off
rem Asks the server to shut down (it also stops the Ollama copy it started).
curl -s -X POST http://127.0.0.1:8765/shutdown >nul 2>nul && echo Server stopping. || echo Server was not running.
