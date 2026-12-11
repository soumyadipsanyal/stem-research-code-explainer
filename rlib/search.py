"""Hybrid retrieval: BM25 (SQLite FTS5) + dense vectors, fused with RRF, then reranked."""
from __future__ import annotations

import re
import threading
import time

import numpy as np

from . import config, embed, store

STOP = set("""
a an and are as at be by for from has have if in into is it its of on or that the this to was were will with
def class return import from as self cls none true false null nil let var const function fn end then elif else
while for in range len print list dict tuple set int float str bool array np numpy scipy torch math plt pyplot
append extend zeros ones empty shape size reshape copy sum max min abs sqrt exp log arange linspace
rand randn seed value values result results tmp temp data out res idx index i j k n m x y z
get set update init main args kwargs lambda try except raise assert pass break continue yield with open file
std vector auto void double size_t include using namespace public private static new delete
""".split())


def code_terms(text: str, limit: int = 40) -> list[str]:
    """Words worth searching for in code: identifiers split on snake/camel case, comment words."""
    words = []
    for ident in re.findall(r"[A-Za-z][A-Za-z0-9_]*", text):
        for part in re.split(r"_+|(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", ident):
            p = part.lower()
            if len(p) >= 3 and p not in STOP and not p.isdigit():
                words.append(p)
    seen, out = set(), []
    for w in words:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:limit]


def fts_query(terms: list[str]) -> str:
    safe = [t.replace('"', "") for t in terms if t.strip()]
    return " OR ".join(f'"{t}"' for t in safe)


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


def search(query: str, keyword_text: str | None = None, k: int | None = None,
           rerank: bool = True) -> dict:
    """query: natural-language description; keyword_text: extra text (e.g. code) for BM25."""
    cfg = config.load()["search"]
    k = k or cfg["top_k"]
    n = cfg["candidates"]
    t0 = time.perf_counter()
    INDEX.refresh()

    terms = code_terms(query + "\n" + (keyword_text or ""))
    sparse = store.fts(fts_query(terms), n)
    qvec = embed.encode([query])[0]
    dense = INDEX.dense(qvec, n)
    t1 = time.perf_counter()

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
    if scores is not None:
        ranked = sorted(zip(order, scores.tolist()), key=lambda x: x[1], reverse=True)
    else:
        ranked = [(c, fused[c]) for c in order]
    t2 = time.perf_counter()

    results = []
    for cid, score in ranked[:k]:
        c = chunks[cid]
        results.append({
            "id": cid,
            "citation": store.citation(c),
            "source": c["short"],
            "title": c["title"],
            "heading": c["heading_path"],
            "section": c["section"],
            "labels": c["labels"],
            "page": c["page_start"],
            "pdf": c["path"],
            "text": c["text"],
            "score": round(float(score), 4),
        })
    return {
        "query": query,
        "terms": terms,
        "results": results,
        "timings": {"retrieve_ms": round((t1 - t0) * 1000), "rerank_ms": round((t2 - t1) * 1000)},
    }
