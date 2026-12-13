"""Local HTTP server used by the VS Code extension and the MCP server.

Run from the app folder with the .venv's Python:  python -m rlib.server
"""
from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from . import config, embed, engine, ingest, llm, pages, search, store

log = logging.getLogger("rlib")
STATE = {"search": None, "search_ready": False, "llm_ready": False, "llm_error": None}
_server: uvicorn.Server | None = None


def _setup_logging() -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = logging.FileHandler(config.paths()["log"], encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)


def _warm() -> None:
    """Load the models this computer uses, if any, so that the first search does not wait for them."""
    try:
        with embed.LOADING:  # until all of them are there: a PDF that waits in the inbox is read after that
            STATE["search"] = search.method()
            if STATE["search"] == "models":
                embed.warm()
                log.info("embedding model and reranker loaded")
        if STATE["search"] == "models":
            added = ingest.add_missing_vectors()
            if added:
                log.info("%d passages added without the search models now have vectors", added)
        STATE["search_ready"] = True
    except Exception as e:
        log.exception("search is not ready: %s", e)
    if llm.query_backend() is llm.OLLAMA:
        try:
            llm.OLLAMA.warm()
            STATE["llm_ready"] = True
            log.info("local model %s loaded", llm.OLLAMA.model)
        except llm.NotSetUp as e:
            STATE["llm_error"] = str(e)
            log.info("searching without a language model: %s", e)
        except Exception as e:
            STATE["llm_error"] = str(e)
            log.error("local model not ready: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init()
    threading.Thread(target=_warm, daemon=True, name="warm").start()
    watcher = None
    scfg = config.load()["server"]
    if scfg["watch_inbox"]:
        watcher = ingest.InboxWatcher(scfg["watch_seconds"])
        watcher.start()
    pid = config.paths()["library"] / "server.pid"
    pid.write_text(str(os.getpid()))
    yield
    if watcher:
        watcher.stop_event.set()
    llm.OLLAMA.stop()
    pid.unlink(missing_ok=True)
    log.info("server stopped")


app = FastAPI(title="Research library", lifespan=lifespan)


class RunBody(BaseModel):
    mode: str = "theory"          # auto | theory | explain | ask
    code: str = ""
    filename: str = ""
    language: str = ""
    question: str = ""
    k: int | None = None


class SearchBody(BaseModel):
    query: str
    k: int = 5
    rerank: bool = True


class OpenBody(BaseModel):
    id: int | None = None
    pdf: str | None = None
    page: int | None = None


class LinkedPage(BaseModel):
    """What a saved link says about its page (see vscode-extension/links.js)."""
    model_config = ConfigDict(coerce_numbers_to_str=True)  # the file can have been edited by hand: "year": 2020

    title: str | None = None
    authors: str | None = None
    year: str | None = None
    doi: str | None = None
    arxiv: str | None = None
    section: str | None = None
    item: str | None = None       # such as "eq. (2.14)"
    page: int | None = None       # as printed on it
    pdf_page: int | None = None
    pdf_pages: int | None = None


class PageBody(BaseModel):
    id: int | None = None         # a passage: its first page
    source: int | None = None     # or a book or paper, and a page of its PDF
    page: int = 1
    item: str = ""                # to mark on the page
    link: LinkedPage | None = None  # or the page that a saved link is about
    width: int = 1200             # of the picture, in pixels


@app.get("/health")
def health():
    srcs = store.sources()
    backend, note = llm.explain_backend()
    return {
        "ok": True,
        "library": str(config.paths()["library"]),
        "search": STATE["search"],  # "keywords" or "models"
        "search_ready": STATE["search_ready"],
        "llm_ready": STATE["llm_ready"],
        "llm_error": STATE["llm_error"],
        "sources": len(srcs),
        "chunks": sum(s["chunks"] for s in srcs),
        "ingest": ingest.STATUS,
        "explain_backend": backend.label if backend else None,
        "explain_note": note,
        "month_usd": round(llm.month_spend(), 4),
    }


@app.post("/run")
def run(body: RunBody):
    if body.mode not in {"auto", "theory", "explain", "ask"}:
        raise HTTPException(400, "mode must be auto, theory, explain or ask")

    def events():
        try:
            for ev in engine.run(body.mode, body.code, body.filename, body.language, body.question, body.k):
                yield json.dumps(ev, ensure_ascii=False) + "\n"
        except Exception as e:
            log.exception("run failed")
            yield json.dumps({"type": "error", "text": f"{type(e).__name__}: {e}"}) + "\n"

    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.post("/search")
def do_search(body: SearchBody):
    return search.search(body.query, k=body.k, rerank=body.rerank)


@app.get("/sources")
def sources():
    return store.sources()


@app.get("/chunk/{chunk_id}")
def get_chunk(chunk_id: int, neighbours: int = 0):
    rows = store.neighbours(chunk_id, neighbours) if neighbours else list(store.get_chunks([chunk_id]).values())
    if not rows:
        raise HTTPException(404, "no such chunk")
    for r in rows:
        r["citation"] = store.citation(r)
    return rows


@app.post("/page")
def page(body: PageBody):
    """A page as a picture, with what on it code can be linked to."""
    try:
        if body.link is not None:
            return pages.of_link(body.link.model_dump(exclude_none=True), body.width)
        if body.id is not None:
            return pages.of_passage(body.id, body.width)
        if body.source is not None:
            return pages.of_page(body.source, body.page, body.width, body.item)
    except pages.NotThere as e:
        raise HTTPException(404, str(e)) from None
    raise HTTPException(400, "give id, source or link")


def viewer_command(pdf: str, page: int) -> str | list[str]:
    """The command that opens `pdf` at `page`: [viewer] pdf_command, or for "auto" Edge on Windows (it
    honours #page=N) and the default viewer elsewhere (which opens at the first page)."""
    path = Path(pdf).resolve()
    uri = path.as_uri() + f"#page={page}"
    cmd = config.load()["viewer"]["pdf_command"]
    if cmd == "auto":
        if sys.platform == "win32":
            cmd = 'cmd /c start "" msedge "{uri}"'
        else:
            return ["open" if sys.platform == "darwin" else "xdg-open", str(path)]
    cmd = cmd.format(uri=uri, path=str(path), page=page)
    return cmd if sys.platform == "win32" else shlex.split(cmd)


def open_pdf(pdf: str, page: int) -> None:
    cmd = viewer_command(pdf, page)
    if sys.platform == "win32":
        subprocess.Popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


@app.post("/open")
def open_route(body: OpenBody):
    pdf, page = body.pdf, body.page or 1
    if body.id is not None:
        c = store.get_chunks([body.id]).get(body.id)
        if not c:
            raise HTTPException(404, "no such chunk")
        pdf, page = c["path"], c["page_start"]
    if not pdf:
        raise HTTPException(400, "give id or pdf")
    open_pdf(pdf, page)
    return {"ok": True}


@app.post("/ingest")
def ingest_now():
    threading.Thread(target=ingest.scan_inbox, daemon=True).start()
    return {"ok": True, "status": ingest.STATUS}


@app.post("/shutdown")
def shutdown():
    if _server:
        _server.should_exit = True
    return {"ok": True}


def already_running(host: str, port: int) -> bool:
    try:
        return httpx.get(f"http://{host}:{port}/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def main() -> None:
    global _server
    cfg = config.load()["server"]
    if already_running(cfg["host"], cfg["port"]):
        print(f"Research library server is already running on port {cfg['port']}.")
        return
    _setup_logging()
    _server = uvicorn.Server(uvicorn.Config(app, host=cfg["host"], port=cfg["port"], log_level="warning"))
    _server.run()


if __name__ == "__main__":
    main()
