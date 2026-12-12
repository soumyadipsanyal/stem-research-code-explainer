"""SQLite store: sources, section chunks, an FTS5 index (BM25) and, with the search models, embedding vectors."""
from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL,
    file_hash TEXT UNIQUE NOT NULL,
    title TEXT, authors TEXT, year TEXT, arxiv TEXT, doi TEXT,
    kind TEXT, short TEXT,
    page_offset INTEGER,          -- printed page = PDF page - page_offset; NULL = unknown
    pages INTEGER, engine TEXT, added_at REAL
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    ord INTEGER, heading_path TEXT, section TEXT,
    page_start INTEGER, page_end INTEGER, labels TEXT, text TEXT
);
CREATE INDEX IF NOT EXISTS chunks_source ON chunks(source_id, ord);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, heading_path, labels, content='chunks', content_rowid='id',
    tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text, heading_path, labels)
    VALUES (new.id, new.text, new.heading_path, new.labels);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text, heading_path, labels)
    VALUES ('delete', old.id, old.text, old.heading_path, old.labels);
END;
CREATE TABLE IF NOT EXISTS vectors (
    chunk_id INTEGER PRIMARY KEY REFERENCES chunks(id) ON DELETE CASCADE,
    vec BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_lock = threading.Lock()


@contextmanager
def connect(db: Path | None = None):
    db = db or config.paths()["db"]
    con = sqlite3.connect(db, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init() -> None:
    with connect() as con:
        con.executescript(SCHEMA)


def version() -> int:
    with connect() as con:
        row = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
        return int(row["value"]) if row else 0


def _bump(con) -> None:
    con.execute(
        "INSERT INTO meta(key, value) VALUES('version', '1') "
        "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1"
    )


def short_name(title: str, authors: str) -> str:
    if authors:
        first = authors.replace(" and ", ",").replace(";", ",").split(",")[0].strip()
        if first:
            return first.split()[-1]
    title = title.split(":")[0].strip()
    return title[:40]


def _insert_chunks(con, sid: int, chunks, vectors) -> None:
    for i, c in enumerate(chunks):
        cid = con.execute(
            "INSERT INTO chunks(source_id, ord, heading_path, section, page_start, page_end, labels, text) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (sid, i, c.heading_path, c.section, c.page_start, c.page_end, "; ".join(c.labels), c.text),
        ).lastrowid
        if vectors is not None:
            _add_vector(con, cid, vectors[i])


def _add_vector(con, chunk_id: int, vec) -> None:
    con.execute("INSERT OR REPLACE INTO vectors(chunk_id, vec) VALUES (?, ?)",
                (chunk_id, np.asarray(vec, dtype=np.float16).tobytes()))


def add_source(path: Path, file_hash: str, meta, engine: str, chunks, vectors: np.ndarray | None) -> int:
    """Insert a source with its chunks, and their vectors if there are any, in one transaction."""
    with _lock, connect() as con:
        cur = con.execute(
            "INSERT INTO sources(path, file_hash, title, authors, year, arxiv, doi, kind, short, "
            "page_offset, pages, engine, added_at) VALUES (?,?,?,?,?,?,?,?,?,NULL,?,?,?)",
            (str(path), file_hash, meta.title, meta.authors, meta.year, meta.arxiv, meta.doi,
             meta.kind, short_name(meta.title, meta.authors), meta.pages, engine, time.time()),
        )
        sid = cur.lastrowid
        _insert_chunks(con, sid, chunks, vectors)
        _bump(con)
        return sid


def replace_chunks(sid: int, chunks, vectors: np.ndarray | None, engine: str) -> None:
    with _lock, connect() as con:
        con.execute("DELETE FROM chunks WHERE source_id=?", (sid,))
        con.execute("UPDATE sources SET engine=? WHERE id=?", (engine, sid))
        _insert_chunks(con, sid, chunks, vectors)
        _bump(con)


def without_vectors() -> list[dict]:
    """Chunks that have no vector: they were added without the search models."""
    with connect() as con:
        rows = con.execute("SELECT id, heading_path, text FROM chunks WHERE id NOT IN (SELECT chunk_id FROM vectors) "
                           "ORDER BY id").fetchall()
        return [dict(r) for r in rows]


def add_vectors(ids: list[int], vectors: np.ndarray) -> None:
    with _lock, connect() as con:
        for cid, v in zip(ids, vectors):
            if con.execute("SELECT 1 FROM chunks WHERE id=?", (cid,)).fetchone():  # not removed meanwhile
                _add_vector(con, cid, v)
        _bump(con)


def has_hash(file_hash: str) -> bool:
    with connect() as con:
        return con.execute("SELECT 1 FROM sources WHERE file_hash=?", (file_hash,)).fetchone() is not None


def remove_source(sid: int) -> None:
    with _lock, connect() as con:
        con.execute("DELETE FROM sources WHERE id=?", (sid,))
        _bump(con)


def update_source(sid: int, **fields) -> None:
    allowed = {"title", "authors", "year", "kind", "short", "page_offset", "path"}
    sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
    if not sets:
        return
    with _lock, connect() as con:
        con.execute(f"UPDATE sources SET {', '.join(k + '=?' for k in sets)} WHERE id=?",
                    (*sets.values(), sid))
        _bump(con)


def sources() -> list[dict]:
    with connect() as con:
        rows = con.execute(
            "SELECT s.*, COUNT(c.id) AS chunks FROM sources s LEFT JOIN chunks c ON c.source_id = s.id "
            "GROUP BY s.id ORDER BY s.kind, s.short"
        ).fetchall()
        return [dict(r) for r in rows]


def source(sid: int) -> dict | None:
    with connect() as con:
        row = con.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None


def chunks_on(sid: int, page: int) -> list[dict]:
    """The chunks that a PDF page has a part of, in the book's order."""
    with connect() as con:
        ids = [r["id"] for r in con.execute(
            "SELECT id FROM chunks WHERE source_id=? AND ? BETWEEN page_start AND page_end ORDER BY ord", (sid, page))]
    got = get_chunks(ids)
    return [got[i] for i in ids if i in got]


def section_pages(sid: int, section: str) -> list[int]:
    """The PDF pages that a section is on, from the first to the last."""
    with connect() as con:
        a, b = con.execute("SELECT MIN(page_start), MAX(page_end) FROM chunks WHERE source_id=? AND section=?",
                           (sid, section)).fetchone()
        return list(range(a, b + 1)) if a else []


def load_vectors() -> tuple[np.ndarray, np.ndarray]:
    with connect() as con:
        rows = con.execute("SELECT chunk_id, vec FROM vectors ORDER BY chunk_id").fetchall()
    if not rows:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 1), dtype=np.float32)
    ids = np.array([r["chunk_id"] for r in rows], dtype=np.int64)
    mat = np.stack([np.frombuffer(r["vec"], dtype=np.float16) for r in rows]).astype(np.float32)
    return ids, mat


def fts(query: str, limit: int) -> list[tuple[int, float]]:
    if not query.strip():
        return []
    with connect() as con:
        try:
            rows = con.execute(
                "SELECT rowid, bm25(chunks_fts, 1.0, 4.0, 2.0) AS s FROM chunks_fts "  # text, headings, labels
                "WHERE chunks_fts MATCH ? ORDER BY s LIMIT ?",
                (query, limit),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [(r["rowid"], -r["s"]) for r in rows]


def get_chunks(ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    with connect() as con:
        rows = con.execute(
            f"SELECT c.*, s.short, s.title, s.path, s.page_offset, s.kind, s.year, s.arxiv, s.doi, s.engine "
            f"FROM chunks c JOIN sources s ON s.id = c.source_id WHERE c.id IN ({marks})",
            ids,
        ).fetchall()
    return {r["id"]: dict(r) for r in rows}


def neighbours(chunk_id: int, n: int) -> list[dict]:
    with connect() as con:
        row = con.execute("SELECT source_id, ord FROM chunks WHERE id=?", (chunk_id,)).fetchone()
        if not row:
            return []
        ids = [r["id"] for r in con.execute(
            "SELECT id FROM chunks WHERE source_id=? AND ord BETWEEN ? AND ? ORDER BY ord",
            (row["source_id"], row["ord"] - n, row["ord"] + n),
        )]
    got = get_chunks(ids)
    return [got[i] for i in ids if i in got]


def citation(c: dict) -> str:
    parts = [c["short"]]
    if c.get("section"):
        parts.append("§" + c["section"])
    p0, p1 = c["page_start"], c["page_end"]
    # Pages before printed page 1 (front matter numbered i, ii, ...) keep their PDF page number.
    if c.get("page_offset") is not None and p0 - c["page_offset"] >= 1:
        a, b = p0 - c["page_offset"], p1 - c["page_offset"]
        parts.append(f"p. {a}" if a == b else f"pp. {a}–{b}")
    else:
        parts.append(f"PDF p. {p0}" if p0 == p1 else f"PDF pp. {p0}–{p1}")
    return ", ".join(parts)
