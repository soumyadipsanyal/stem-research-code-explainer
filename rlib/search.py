"""Finding passages, in one of two ways ([search] method):

  keywords - the words in the code or question, ranked with BM25 (SQLite FTS5). Any computer, a few milliseconds.
  models   - keywords and meaning (embedding vectors) together, then reranked. Needs a graphics card.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from . import config, embed, keywords, store


def method() -> str:
    """"keywords" or "models". "auto" takes the models if they are installed and have a graphics card to run on:
    without one the reranker alone takes most of a minute for each search."""
    wanted = config.load()["search"]["method"]
    if wanted == "auto":
        return "models" if embed.on_gpu() else "keywords"
    if wanted not in ("keywords", "models"):
        raise config.ConfigError(f'[search] method is "{wanted}": it must be "auto", "keywords" or "models".')
    if wanted == "models" and config.load()["embed"]["model"] != "hash" and not embed.installed():
        raise config.ConfigError('[search] method = "models" needs the full version: run setup with "full" (see README.md).')
    return wanted


class Index:
    def __init__(self):
        self._lock = threading.Lock()
        self.version = -1
        self.ids = np.zeros(0, dtype=np.int64)
        self.mat = np.zeros((0, 1), dtype=np.float32)

    def refresh(self) -> None:
        v = store.version()
        if v != self.version:
            with self._lock:
                self.ids, self.mat = store.load_vectors()
                self.version = v

    def dense(self, qvec: np.ndarray, n: int) -> list[tuple[int, float]]:
        if len(self.ids) == 0:
            return []
        sims = self.mat @ qvec
        n = min(n, len(sims))
        top = np.argpartition(-sims, n - 1)[:n]
        top = top[np.argsort(-sims[top])]
        return [(int(self.ids[i]), float(sims[i])) for i in top]


INDEX = Index()


def _fuse_and_rerank(query: str, sparse: list[tuple[int, float]], n: int, rerank: bool) -> tuple[list, dict, float]:
    """(ranked [(chunk id, score)], the chunks, when the reranking began)"""
    INDEX.refresh()
    dense = INDEX.dense(embed.encode([query])[0], n)
    t = time.perf_counter()
    fused: dict[int, float] = {}
    for hits in (sparse, dense):
        for rank, (cid, _) in enumerate(hits):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank)
    order = sorted(fused, key=fused.get, reverse=True)[:n]
    chunks = store.get_chunks(order)
    order = [c for c in order if c in chunks]
    scores = None
    if rerank and order:
        scores = embed.rerank(query, [chunks[c]["heading_path"] + "\n" + chunks[c]["text"] for c in order])
    if scores is None:
        return [(c, fused[c]) for c in order], chunks, t
    return sorted(zip(order, scores.tolist()), key=lambda x: x[1], reverse=True), chunks, t


def search(query: str, code: str = "", filename: str = "", k: int | None = None, rerank: bool = True) -> dict:
    """query: what to look for, in words. code and filename add their words to the keyword search."""
    cfg = config.load()["search"]
    k = k or cfg["top_k"]
    t0 = time.perf_counter()
    how = method()
    terms = keywords.terms(query + "\n" + code)
    match = keywords.fts_query(terms, twice=keywords.names(code, filename))
    sparse = store.fts(match, cfg["candidates"] if how == "models" else k)
    if how == "models":
        ranked, chunks, t1 = _fuse_and_rerank(query, sparse, cfg["candidates"], rerank)
    else:
        ranked, chunks, t1 = sparse, store.get_chunks([c for c, _ in sparse]), time.perf_counter()
    t2 = time.perf_counter()

    results = []
    for cid, score in ranked[:k]:
        c = chunks.get(cid)
        if c is None:  # removed while searching
            continue
        results.append({
            "id": cid,
            "citation": store.citation(c),
            "source": c["short"],
            "title": c["title"],
            "heading": c["heading_path"],
            "section": c["section"],
            "labels": c["labels"],
            "page": c["page_start"],
            "page_end": c["page_end"],
            "pdf": c["path"],
            "text": c["text"],
            "engine": c["engine"],  # who read the PDF: "marker" writes LaTeX, "pymupdf" plain text
            "score": round(float(score), 4),
        })
    return {
        "query": query,
        "terms": terms,
        "method": how,
        "results": results,
        "timings": {"retrieve_ms": round((t1 - t0) * 1000), "rerank_ms": round((t2 - t1) * 1000)},
    }
