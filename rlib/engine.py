"""The pipeline behind every shortcut. Yields events that the server streams as NDJSON.

Modes
  auto    - search straight from the code (no language model). Used on save.
  theory  - quick results from the code; if there is a local model, it then writes a query and results refine.
  explain - theory, then the explainer streams an answer grounded in the passages.
  ask     - your question (plus code, if any) -> passages -> grounded answer.

Without a language model explain and ask stop at the passages and say so.
"""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterator

from . import config, keywords, llm, prompts
from .search import search

PASSAGE_CHARS = 2500
_QUERY_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="query-writer")


def write_query(writer, code: str, filename: str, language: str) -> str:
    """One-line search query written by a language model from the code."""
    return writer.complete(prompts.system("query"), prompts.query_user(code, filename, language),
                           max_tokens=70, temperature=0.0).strip().splitlines()[0].strip()


def comments(code: str) -> str:
    found = re.findall(r"(?:#|//)\s?(.*)$", code, re.M)
    for a, b in re.findall(r'"""(.*?)"""|\'\'\'(.*?)\'\'\'', code, re.S):
        found.append(a or b)
    return " ".join(x.strip() for x in found if x and x.strip())[:1500]


def direct_query(code: str, filename: str) -> str:
    return " ".join([keywords.stem(filename).replace("_", " "), comments(code),
                     " ".join(keywords.terms(code, 30))]).strip()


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
        res = search(question, code, filename, k=k)
        timings["results_ms"] = ms()
        yield {"type": "results", "stage": "final", **res}
        results = res["results"]
    else:
        if not code.strip():
            yield {"type": "error", "text": "No code to read: select some code or put the cursor inside a function."}
            return
        # The local model writes its query while the quick search runs: on one GPU the two overlap
        # enough that the refined results come about 0.2 s sooner (quick results about 0.1 s later).
        writer = llm.query_backend() if mode != "auto" else None
        query = _QUERY_POOL.submit(write_query, writer, code, filename, language) if writer else None
        quick = search(direct_query(code, filename), code, filename, k=k)
        timings["quick_ms"] = ms()
        yield {"type": "results", "stage": "quick" if query else "final", **quick}
        results = quick["results"]
        if query:
            try:
                q = query.result()
                timings["query_ms"] = ms()
                refined = search(q, code, filename, k=k)
                timings["results_ms"] = ms()
                yield {"type": "results", "stage": "final", **refined}
                results = refined["results"]
            except (llm.BackendError, IndexError) as e:
                yield {"type": "results", "stage": "final", **quick}
                if not isinstance(e, llm.NotSetUp) or config.load()["llm"]["query_backend"] != "auto":
                    yield {"type": "note", "text": f"Query model unavailable, showing results from the code itself. ({e})"}
        if mode in ("auto", "theory"):
            yield {"type": "done", "timings": timings}
            return

    if not results:
        yield {"type": "token", "text": "Not in your library: nothing matched."}
        yield {"type": "done", "timings": timings}
        return

    backend, note = llm.explain_backend()
    if backend is None:
        yield {"type": "note", "text": "These are the passages only: [llm] explain_backend in config.toml is \"none\"."}
        yield {"type": "done", "timings": timings}
        return
    if note:
        yield {"type": "note", "text": note}
    system = prompts.system("ask" if mode == "ask" else "explain")
    user = prompts.explain_user(code, filename, language, _trim(results), question)
    first = True
    try:
        try:
            for text in backend.stream(system, user):
                if first:
                    timings["first_token_ms"] = ms()
                    first = False
                yield {"type": "token", "text": text}
        except llm.BackendError as e:
            if backend is not llm.CLAUDE:
                raise
            yield {"type": "note", "text": f"Claude failed ({e}); answering with the local model."}
            backend = llm.OLLAMA
            for text in backend.stream(system, user):
                yield {"type": "token", "text": text}
    except llm.NotSetUp as e:
        yield {"type": "note", "text": f"These are the passages only. A written answer needs a language model, and {e}. "
                                       "README.md, \"Written explanations\", says how to add one."}
        yield {"type": "done", "timings": timings}
        return
    except llm.BackendError as e:
        yield {"type": "error", "text": str(e)}
        return
    timings["total_ms"] = ms()
    done = {"type": "done", "backend": backend.label, "timings": timings}
    if backend is llm.CLAUDE:
        done["cost_usd"] = round(llm.CLAUDE.last_cost, 5)
        done["month_usd"] = round(llm.month_spend(), 4)
    yield done
