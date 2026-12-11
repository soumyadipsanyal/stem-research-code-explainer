"""The pipeline behind every shortcut. Yields events that the server streams as NDJSON.

Modes
  auto    - search straight from the code (no model). Used on save.
  theory  - quick results from the code, then a local model writes a query and results refine.
  explain - theory, then the explainer streams an answer grounded in the passages.
  ask     - your question (plus code, if any) -> passages -> grounded answer.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from . import llm, prompts
from .search import code_terms, search

PASSAGE_CHARS = 2500
_QUERY_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="query-writer")


def write_query(code: str, filename: str, language: str) -> str:
    """One-line search query written by the local model from the code."""
    return llm.query_backend().complete(prompts.system("query"), prompts.query_user(code, filename, language),
                                        max_tokens=70, temperature=0.0).strip().splitlines()[0].strip()


def comments(code: str) -> str:
    found = re.findall(r"(?:#|//)\s?(.*)$", code, re.M)
    for a, b in re.findall(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'', code, re.S):
        found.append(a or b)
    return " ".join(x.strip() for x in found if x and x.strip())[:1500]


def direct_query(code: str, filename: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", filename.replace("\\", "/").split("/")[-1])
    return " ".join([stem.replace("_", " "), comments(code), " ".join(code_terms(code, 30))]).strip()


def _trim(results: list[dict]) -> list[dict]:
    out = []
    for r in results:
        r = dict(r)
        if len(r["text"]) > PASSAGE_CHARS:
            r["text"] = r["text"][:PASSAGE_CHARS] + " ..."
        out.append(r)
    return out


def run(mode: str, code: str = "", filename: str = "", language: str = "", question: str = "",
        k: int | None = None) -> Iterator[dict]:
    t0 = time.perf_counter()
    timings: dict[str, int] = {}

    def ms() -> int:
        return round((time.perf_counter() - t0) * 1000)

    if mode == "ask":
        if not question.strip():
            yield {"type": "error", "text": "Type a question first."}
            return
        res = search(question, keyword_text=code, k=k)
        timings["results_ms"] = ms()
        yield {"type": "results", "stage": "final", **res}
        results = res["results"]
    else:
        if not code.strip():
            yield {"type": "error", "text": "No code to read: select some code or put the cursor inside a function."}
            return
        # The local model writes its query while the quick search runs: on one GPU the two overlap
        # enough that the refined results come about 0.2 s sooner (quick results about 0.1 s later).
        query = _QUERY_POOL.submit(write_query, code, filename, language) if mode != "auto" else None
        quick = search(direct_query(code, filename), keyword_text=code, k=k)
        timings["quick_ms"] = ms()
        yield {"type": "results", "stage": "quick" if mode != "auto" else "final", **quick}
        results = quick["results"]
        if mode == "auto":
            yield {"type": "done", "timings": timings}
            return
        try:
            q = query.result()
            timings["query_ms"] = ms()
            refined = search(q, keyword_text=code, k=k)
            timings["results_ms"] = ms()
            yield {"type": "results", "stage": "final", **refined}
            results = refined["results"]
        except (llm.BackendError, IndexError) as e:
            yield {"type": "note", "text": f"Query model unavailable, showing results from the code itself. ({e})"}
        if mode == "theory":
            yield {"type": "done", "timings": timings}
            return

    if not results:
        yield {"type": "token", "text": "Not in your library: nothing matched."}
        yield {"type": "done", "timings": timings}
        return

    backend, note = llm.explain_backend()
    if note:
        yield {"type": "note", "text": note}
    system = prompts.system("ask" if mode == "ask" else "explain")
    user = prompts.explain_user(code, filename, language, _trim(results), question)
    first = True
    try:
        for text in backend.stream(system, user):
            if first:
                timings["first_token_ms"] = ms()
                first = False
            yield {"type": "token", "text": text}
    except llm.BackendError as e:
        if backend is llm.CLAUDE:
            yield {"type": "note", "text": f"Claude failed ({e}); answering with the local model."}
            backend = llm.OLLAMA
            for text in backend.stream(system, user):
                yield {"type": "token", "text": text}
        else:
            yield {"type": "error", "text": str(e)}
            return
    timings["total_ms"] = ms()
    done = {"type": "done", "backend": backend.label, "timings": timings}
    if backend is llm.CLAUDE:
        done["cost_usd"] = round(llm.CLAUDE.last_cost, 5)
        done["month_usd"] = round(llm.month_spend(), 4)
    yield done
