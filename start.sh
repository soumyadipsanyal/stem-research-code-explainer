#!/usr/bin/env bash
# Starts the library server in the background, without VS Code (for Claude Code or bulk ingestion).
# VS Code starts and stops it by itself, so you rarely need this. Stop it with ./stop.sh.
cd "$(dirname "$0")"
nohup .venv/bin/python -m rlib.server >/dev/null 2>&1 &
echo "Server starting on the port in config.toml (8765 by default). Models take about 20 s to load."
echo "Log: library/server.log"
