"""Entry point for Claude Code's MCP config (works from any working directory)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rlib.mcp_server import main  # noqa: E402

main()
