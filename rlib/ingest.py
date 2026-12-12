"""Ingestion: PDF -> converted markdown (cached) -> section chunks -> vectors (with the search models) -> index."""
from __future__ import annotations

import gc
import hashlib
import logging
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import chunk, config, convert, embed, search, sources, store, textlayer

log = logging.getLogger("rlib.ingest")
STATUS = {"current": None, "done": [], "errors": []}
_ingest_lock = threading.Lock()
SEP = "\n\n{{{n}}}------------------------------------------------\n\n"


class InUse(RuntimeError):
    """Another program has the PDF open, or is still copying it. It can be added once that is over."""

    def __init__(self, pdf: Path):
        super().__init__(f"{pdf.name} waits in {pdf.parent.name}: another program has it open")


def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _cache_path(h: str, engine: str) -> Path:
    version = f"-{textlayer.VERSION}" if engine == "pymupdf" else ""
    return config.paths()["converted"] / f"{h[:16]}.{engine}{version}.md"


def _pages(pdf: Path, h: str, engine: str) -> list[convert.Page]:
    cache = _cache_path(h, engine)
    if cache.exists():
        return convert.split_paginated(cache.read_text(encoding="utf-8"))
    pages = convert.convert(pdf, engine)
    cache.write_text("".join(SEP.format(n=p.number - 1) + p.text for p in pages), encoding="utf-8")
    return pages


def page_texts(source: dict) -> dict[int, str]:
    """The converted text of each page of a book or paper in the library, by PDF page."""
    kept = _cache_path(source["file_hash"], source["engine"])
    return {p.number: p.text for p in convert.split_paginated(kept.read_text(encoding="utf-8"))} if kept.exists() else {}


def _vectors(texts: list[tuple[str, str]]):
    """One vector for each (heading path, text), or None if the search does without them."""
    if search.method() != "models":
        return None
    return embed.encode([f"{heading}\n{text}"[:4000] for heading, text in texts])


def _passages(pdf: Path, h: str, engine: str) -> tuple[int, list[chunk.Chunk], object]:
    """How many pages the PDF has, its passages and their vectors."""
    pages = _pages(pdf, h, engine)
    chunks = chunk.chunk_pages(pages, max_chars=config.load()["search"]["max_chunk_chars"])
    if not chunks:
        raise RuntimeError("no text in this PDF: its pages are pictures. " + (
            "Make the text searchable first, for example with OCRmyPDF (ocrmypdf in.pdf out.pdf), or use the "
            "full version, which reads the pictures." if engine == "pymupdf" else "Marker found none either."))
    return len(pages), chunks, _vectors([(c.heading_path, c.text) for c in chunks])


def add_missing_vectors() -> int:
    """Vectors for the passages added without the search models, so that a small library becomes a full one."""
    rows = store.without_vectors() if search.method() == "models" else []
    for i in range(0, len(rows), 512):  # saved as it goes, so an interruption loses little
        part = rows[i:i + 512]
        store.add_vectors([r["id"] for r in part], _vectors([(r["heading_path"], r["text"]) for r in part]))
    return len(rows)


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


def _move(src: Path, dest: Path) -> None:
    """Move a file, or leave everything as it was. (shutil.move copies a file that it cannot rename. If another program
    has the file open, the original then stays, and every further try makes another copy.)"""
    try:
        src.rename(dest)
    except OSError:  # dest is on another drive, or the file is open
        try:
            shutil.copy2(src, dest)
            src.unlink()
        except OSError:
            dest.unlink(missing_ok=True)
            raise


def _in_use(pdf: Path) -> bool:
    """Whether a program has the file open in a way that keeps it from being moved. (Only Windows does that.)"""
    try:
        pdf.rename(pdf)
        return False
    except OSError:
        return True


def _park(pdf: Path, why: str) -> None:
    """Move a PDF that was not added to library/failed, with a note beside it that says why."""
    dest = _unique_dest(config.paths()["failed"], pdf.name)
    try:
        _move(pdf, dest)
    except OSError as e:
        log.warning("%s stays in %s: %s", pdf.name, pdf.parent.name, e)
    else:
        dest.with_name(dest.name + ".txt").write_text(why + "\n", encoding="utf-8")


def _let_go(error: BaseException | None) -> None:
    """Close what a failed conversion left open: its error still refers to it, and Windows does not move an open file."""
    while error is not None:
        traceback.clear_frames(error.__traceback__)
        error = error.__cause__ or error.__context__
    for _ in range(3):  # PDFium, which Marker reads with, frees a page's text first, then the page, then the document
        gc.collect()


def ingest_file(pdf: Path, engine: str | None = None, move: bool = True) -> int | None:
    """Ingest one PDF. Returns the new source id, or None if it was already in the library. Raises InUse if it is in the
    inbox and cannot be moved from there yet; with any other error it goes to library/failed."""
    engine = convert.engine(engine)
    paths = config.paths()
    in_inbox = move and pdf.parent == paths["inbox"]
    in_staging = move and pdf.parent == paths["staging"]  # a copy that the ingest command made
    with _ingest_lock:
        if in_inbox and _in_use(pdf):
            raise InUse(pdf)
        STATUS["current"] = pdf.name
        try:
            h = file_hash(pdf)
            if store.has_hash(h):
                log.info("already in library: %s", pdf.name)
                if in_staging:
                    pdf.unlink()
                elif in_inbox:
                    _park(pdf, "Duplicate: already in the library.")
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
            n_pages, chunks, vecs = _passages(pdf, h, engine)
            dest = pdf
            if move:
                folder = paths["papers"] if meta.kind == "paper" else paths["books"]
                dest = _unique_dest(folder, pdf.name)
                try:
                    _move(pdf, dest)
                except OSError:
                    if in_inbox and _in_use(pdf):  # opened while it was read; its converted text is kept for the next try
                        raise InUse(pdf) from None
                    raise
            sid = store.add_source(dest, h, meta, engine, chunks, vecs)
            offset = convert.page_offset(dest)
            if offset is not None:  # printed page numbers in citations; 'rlib edit' can correct it
                store.update_source(sid, page_offset=offset)
            try:  # your names and page offsets in library/sources.toml win over the guesses above
                sources.apply([sid])
            except ValueError as e:
                log.warning("%s", e)
            secs = time.perf_counter() - t0
            log.info("ingested %s: %d pages, %d chunks, %.0f s", pdf.name, n_pages, len(chunks), secs)
            STATUS["done"].append({"file": pdf.name, "source_id": sid, "chunks": len(chunks), "seconds": round(secs)})
            return sid
        except InUse:
            raise
        except Exception as e:
            log.error("failed %s: %s", pdf.name, e)
            STATUS["errors"].append({"file": pdf.name, "error": str(e)})
            if (in_inbox or in_staging) and pdf.exists():
                why = f"{e}\n\nWhere it went wrong in the program:\n{traceback.format_exc()}"
                _let_go(e)
                _park(pdf, why)
            raise
        finally:
            STATUS["current"] = None
            del STATUS["done"][:-20]
            del STATUS["errors"][:-20]


def pdfs_in(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".pdf" and p.is_file())


def scan_inbox() -> list[int]:
    ids = []
    for pdf in pdfs_in(config.paths()["inbox"]):
        try:
            sid = ingest_file(pdf)
            if sid:
                ids.append(sid)
        except InUse as e:
            log.warning("%s", e)
        except Exception:  # ingest_file has said why
            pass
    return ids


def reindex(source_id: int | None = None, engine: str | None = None) -> list[str]:
    """Re-chunk and re-embed (after changing the embedding model or chunk size). The PDFs are not read again, unless
    `engine` names another converter (after going from the small version to the full one). Returns the names of
    those that failed: they keep their old passages, and the others go on."""
    failed = []
    for s in store.sources():
        if source_id is not None and s["id"] != source_id:
            continue
        reader = convert.engine(engine) if engine else s["engine"]
        try:
            _, chunks, vecs = _passages(Path(s["path"]), s["file_hash"], reader)
        except Exception as e:
            log.error("failed %s: %s", s["short"], e)
            failed.append(s["short"])
            continue
        store.replace_chunks(s["id"], chunks, vecs, reader)
        log.info("reindexed %s: %d chunks", s["short"], len(chunks))
    return failed


class InboxWatcher(threading.Thread):
    """Polls the inbox; ingests a PDF once its size has stopped changing (copy finished)."""

    def __init__(self, every: float):
        super().__init__(daemon=True, name="inbox-watcher")
        self.every = every
        self.stop_event = threading.Event()
        self.seen: dict[Path, tuple] = {}  # size and time of each PDF at the last look
        self.told: set[Path] = set()  # PDFs in use, which the log has mentioned
        self.stuck: dict[Path, tuple] = {}  # PDFs that failed and could not be moved away: not tried again as they are

    def run(self):
        problem = ""
        while not self.stop_event.wait(self.every):
            try:
                self.look()
                problem = ""
            except OSError as e:  # such as a network drive that is away for a moment
                if str(e) != problem:
                    problem = str(e)
                    log.warning("could not look into the inbox: %s", e)

    def look(self) -> None:
        now = {}
        for pdf in pdfs_in(config.paths()["inbox"]):
            try:
                stat = pdf.stat()
            except OSError:
                continue
            now[pdf] = (stat.st_size, stat.st_mtime_ns)
        for pdf, state in now.items():
            if self.seen.get(pdf) != state or self.stuck.get(pdf) == state:
                continue
            try:
                ingest_file(pdf)
            except InUse as e:
                if pdf not in self.told:
                    log.info("%s", e)
                    self.told.add(pdf)
            except Exception:  # ingest_file has said why
                if pdf.exists():
                    self.stuck[pdf] = state
        self.seen = now
        self.told &= now.keys()
        self.stuck = {pdf: state for pdf, state in self.stuck.items() if pdf in now}
