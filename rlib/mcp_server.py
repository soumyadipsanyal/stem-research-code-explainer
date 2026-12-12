"""MCP server so Claude Code (or another MCP client) can search the library.

Uses the running HTTP server if it is up (shares its loaded models, if it uses any); otherwise searches in this
process. 'python -m rlib claude-code' adds it to Claude Code by running

  claude mcp add research-library -s user -- <app folder>/.venv/<Scripts or bin>/python <app folder>/run_mcp.py
"""
from __future__ import annotations

import logging

import httpx

from . import config, store

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

RULES = (
    "Rules for using results: cite each passage you rely on with its citation exactly as given "
    "(e.g. 'Smith, §2.1.3, p. 87'); copy equations exactly as they appear in a passage, never "
    "re-derive or rewrite them; if nothing relevant comes back, tell the user it is not in their library "
    "rather than answering from memory without saying so."
)


def _instructions() -> str:
    """What Claude is told about the library: its subjects, from [profile] in config.toml, and the rules."""
    profile = config.load()["profile"]
    about = (profile.get("subjects") or profile.get("field") or "").strip()
    return "Search the user's own library of books and papers" + (f" ({about})" if about else "") + ". " + RULES


mcp = _Server("research-library", instructions=_instructions())


def _base() -> str:
    c = config.load()["server"]
    return f"http://{c['host']}:{c['port']}"


def _http(method: str, path: str, **kw):
    try:
        r = httpx.request(method, _base() + path, timeout=30, **kw)
        if r.status_code == 200:
            return r.json()
    except httpx.HTTPError:
        pass
    return None


PLAIN = ("Formulas in the passages marked 'plain text' were taken from the PDF as they are: parts may be missing or out "
         "of order, and □ is a symbol that could not be read. Quote such a formula as it stands and tell the user to "
         "check it on the cited page.")


def _fmt(rows: list[dict]) -> str:
    if not rows:
        return "No passages found: this is not in the library."
    out = [PLAIN] if any(r.get("engine") == "pymupdf" for r in rows) else []
    for i, r in enumerate(rows, 1):
        lab = f"\nLabels: {r['labels']}" if r.get("labels") else ""
        plain = " | plain text" if r.get("engine") == "pymupdf" else ""
        out.append(f"[{i}] chunk_id={r['id']} | {r['citation']} | {r.get('heading') or r.get('heading_path') or ''}"
                   f"{plain}{lab}\n{r['text']}")
    return "\n\n---\n\n".join(out)


@mcp.tool(description="Search the user's library of books and papers. Write the query in textbook "
                      "language (method, theorem or algorithm names, key terms). Returns passages with "
                      "citations and chunk ids. " + RULES)
def search_library(query: str, k: int = 5) -> str:
    k = max(1, min(int(k), 15))
    res = _http("POST", "/search", json={"query": query, "k": k})
    if res is None:
        from .search import search

        res = search(query, k=k)
    return _fmt(res["results"])


@mcp.tool(description="Get the full text of a library chunk by chunk_id, optionally with the "
                      "neighbouring sections before and after it (neighbours=1 or 2). " + RULES)
def get_section(chunk_id: int, neighbours: int = 0) -> str:
    neighbours = max(0, min(int(neighbours), 3))
    rows = _http("GET", f"/chunk/{chunk_id}", params={"neighbours": neighbours})
    if rows is None:
        rows = store.neighbours(chunk_id, neighbours) if neighbours else list(store.get_chunks([chunk_id]).values())
        for r in rows:
            r["citation"] = store.citation(r)
    return _fmt(rows)


@mcp.tool(description="List the books and papers in the user's library.")
def list_sources() -> str:
    rows = store.sources()
    if not rows:
        return "The library is empty."
    return "\n".join(f"{r['short']} ({r['kind']}, {r['year'] or 'n.d.'}): {r['title']} [{r['chunks']} chunks]"
                     for r in rows)


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    store.init()
    mcp.run()


if __name__ == "__main__":
    main()
