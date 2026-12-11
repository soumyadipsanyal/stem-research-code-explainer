#!/usr/bin/env bash
# Asks the server to shut down (it also stops the Ollama it started). Uses the default port 8765.
if curl -s -X POST http://127.0.0.1:8765/shutdown >/dev/null; then
  echo "Server stopping."
else
  echo "Server was not running."
fi
