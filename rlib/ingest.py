"""Ingestion: PDF -> converted markdown (cached) -> section chunks -> vectors -> index."""
from __future__ import annotations

import hashlib
import logging
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import chunk, config, convert, embed, sources, store

log = logging.getLogger("rlib.ingest")
STATUS = {"current": None, "done": [], "errors": []}
_ingest_lock = threading.Lock()
SEP = "\n\n{{{n}}}------------------------------------------------\n\n"


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _cache_path(h: str, engine: str) -> Path:
    return config.paths()["converted"] / f"{h[:16]}.{engine}.md"


def _pages(pdf: Path, h: str, engine: str) -> list[convert.Page]:
    cache = _cache_path(h, engine)
    if cache.exists():
        return convert.split_paginated(cache.read_text(encoding="utf-8"))
    pages = convert.convert(pdf, engine=engine)
    cache.write_text("".join(SEP.format(n=p.number - 1) + p.text for p in pages), encoding="utf-8")
    return pages


def _embed_chunks(chunks: list[chunk.Chunk]):
    return embed.encode([(c.heading_path + "\n" + c.text)[:4000] for c in chunks])


def library_kind(pdf: Path) -> str | None:
    """'book' or 'paper' if the PDF is already filed in library\\books or library\\papers (or a subfolder).
    Such files are indexed where they are: copying them through staging would file a duplicate 'X (2).pdf'."""
    paths = config.paths()
    target = pdf.resolve()
    for kind, folder in (("book", paths["books"]), ("paper", paths["papers"])):
        if target.is_relative_to(folder.resolve()):
            return kind
    return None


def _unique_dest(folder: Path, name: str) -> Path:
    dest = folder / name
    i = 2
    while dest.exists():
        dest = folder / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    return dest


def ingest_file(pdf: Path, engine: str | None = None, move: bool = True) -> int | None:
    """Ingest one PDF. Returns the new source id, or None if it was already in the library."""
    engine = engine or config.load()["convert"]["engine"]
    paths = config.paths()
    with _ingest_lock:
        STATUS["current"] = pdf.name
        try:
            h = file_hash(pdf)
            if store.has_hash(h):
                log.info("already in library: %s", pdf.name)
                if move and pdf.parent == paths["staging"]:
                    pdf.unlink()
                elif move and pdf.parent == paths["inbox"]:
                    shutil.move(str(pdf), _unique_dest(paths["failed"], pdf.name))
                    (paths["failed"] / (pdf.name + ".txt")).write_text("Duplicate: already in the library.\n")
                return None
            t0 = time.perf_counter()
            meta = convert.read_meta(pdf)
            filed = library_kind(pdf)
            if filed:  # already in books\ or papers\: the folder says what it is, and it stays put
                meta.kind = filed
                move = False
                folder = paths["books"] if filed == "book" else paths["papers"]
                if pdf.parent.resolve() != folder.resolve() and convert.chapter_info(pdf):
                    meta.title = f"{pdf.parent.name}: {meta.title}"  # chapter file inside a book's folder
            pages = _pages(pdf, h, engine)
            chunks = chunk.chunk_pages(pages, max_chars=config.load()["search"]["max_chunk_chars"])
            if not chunks:
                raise RuntimeError("no text found (scanned PDF? try engine = \"marker\")")
            vecs = _embed_chunks(chunks)
            dest = pdf
            if move:
                folder = paths["papers"] if meta.kind == "paper" else paths["books"]
                dest = _unique_dest(folder, pdf.name)
                shutil.move(str(pdf), dest)
            sid = store.add_source(dest, h, meta, engine, chunks, vecs)
            offset = convert.page_offset(dest)
            if offset is not None:  # printed page numbers in citations; 'rlib edit' can correct it
                store.update_source(sid, page_offset=offset)
            try:  # your names and page offsets in library/sources.toml win over the guesses above
                sources.apply([sid])
            except ValueError as e:
                log.warning("%s", e)
            secs = time.perf_counter() - t0
            log.info("ingested %s: %d pages, %d chunks, %.0f s", pdf.name, len(pages), len(chunks), secs)
            STATUS["done"].append({"file": pdf.name, "source_id": sid, "chunks": len(chunks), "seconds": round(secs)})
            return sid
        except Exception as e:  # keep the watcher alive; park the file with the reason
            log.error("failed %s: %s", pdf.name, e)
            STATUS["errors"].append({"file": pdf.name, "error": str(e)})
            if move and pdf.exists() and pdf.parent in (paths["inbox"], paths["staging"]):
                dest = _unique_dest(paths["failed"], pdf.name)
                shutil.move(str(pdf), dest)
                (paths["failed"] / (dest.name + ".txt")).write_text(traceback.format_exc())
            raise
        finally:
            STATUS["current"] = None
            del STATUS["done"][:-20]
            del STATUS["errors"][:-20]


def scan_inbox() -> list[int]:
    ids = []
    for pdf in sorted(config.paths()["inbox"].glob("*.pdf")):
        try:
            sid = ingest_file(pdf)
            if sid:
                ids.append(sid)
        except Exception:
            pass
    return ids


def reindex(source_id: int | None = None) -> None:
    """Re-chunk from the cached conversion and re-embed (after changing the embedding model
    or chunk size). Does not re-run PDF conversion."""
    for s in store.sources():
        if source_id is not None and s["id"] != source_id:
            continue
        pages = _pages(Path(s["path"]), s["file_hash"], s["engine"])
        chunks = chunk.chunk_pages(pages, max_chars=config.load()["search"]["max_chunk_chars"])
        vecs = _embed_chunks(chunks)
        store.replace_chunks(s["id"], chunks, vecs)
        log.info("reindexed %s: %d chunks", s["short"], len(chunks))


class InboxWatcher(threading.Thread):
    """Polls the inbox; ingests a PDF once its size has stopped changing (copy finished)."""

    def __init__(self, every: float):
        super().__init__(daemon=True, name="inbox-watcher")
        self.every = every
        self.stop_event = threading.Event()
        self.sizes: dict[Path, int] = {}

    def run(self):
        while not self.stop_event.wait(self.every):
            for pdf in sorted(config.paths()["inbox"].glob("*.pdf")):
                try:
                    size = pdf.stat().st_size
                except OSError:
                    continue
                if self.sizes.get(pdf) == size:
                    self.sizes.pop(pdf, None)
                    try:
                        ingest_file(pdf)
                    except Exception:
                        pass
                else:
                    self.sizes[pdf] = size
