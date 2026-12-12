#!/usr/bin/env bash
# Asks the server to shut down (it also stops the Ollama it started).
cd "$(dirname "$0")"
.venv/bin/python -m rlib stop
