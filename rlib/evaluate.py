"""Measure retrieval and answer quality on your own test sets.

  python -m rlib.evaluate retrieval                   recall@1 / recall@5 and latency
  python -m rlib.evaluate retrieval --modes auto      only search straight from the code (no language model)
  python -m rlib.evaluate explain                     answers from the configured backend
  python -m rlib.evaluate explain --compare qwen3.5:9b claude
                                                      same questions, side by side
  --file demo/retrieval.jsonl                         another test file (default: tests/retrieval.jsonl or
                                                      tests/explain.jsonl)

Test files (one JSON object per line; lines starting with // are comments):
  retrieval  {"name": "...", "file": "path/to/code.py", "lines": "12-48",
              "expect": {"source": "Smith", "section": "1.1.3"}}
     "code": "..." can replace file/lines. A relative "file" is relative to the test file's folder.
     "section" matches that section or any subsection. "expect" may also be
     {"source": "...", "heading_contains": "..."} or {"source": "...", "label": "Algorithm 5.7"}, or a list
     of such objects when more than one place in the library is a right answer (any one counts).
  explain    {"name": "...", "file": "...", "lines": "...", "question": "optional"}
Reports go to tests/reports/.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from datetime import datetime
from pathlib import Path

from . import config, embed, engine, llm, search, store

TESTS = config.ROOT / "tests"
REPORTS = TESTS / "reports"
MODES = ("auto", "theory")


def _warm(with_llm: bool = True) -> None:
    """Load the models, if any are used, before timing: the first test should not pay the one-off load (about 20 s)."""
    if search.method() == "models":
        embed.warm()
    if with_llm and llm.query_backend() is llm.OLLAMA:
        try:
            llm.OLLAMA.warm()
        except llm.BackendError as e:
            print(f"local model not ready ({e}); theory mode will search from the code only")


def _load(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"missing {path}: copy the matching .example.jsonl in tests/ and fill it in")
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if line and not line.startswith("//"):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as e:
                raise SystemExit(f"{path.name} line {i}: {e}")
            row["_base"] = path.resolve().parent
            rows.append(row)
    return rows


def _code(t: dict) -> tuple[str, str]:
    if "code" in t:
        return t["code"], t.get("filename", "snippet.py")
    path = Path(t["file"]).expanduser()
    if not path.is_absolute():
        path = Path(t.get("_base", Path.cwd())) / path
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    if t.get("lines"):
        a, b = (int(x) for x in t["lines"].split("-"))
        lines = lines[a - 1:b]
    return "\n".join(lines), path.name


def _hit(r: dict, exp: dict) -> bool:
    if exp.get("source") and exp["source"].lower() not in r["source"].lower():
        return False
    if exp.get("section"):
        s = r.get("section") or ""
        return s == exp["section"] or s.startswith(exp["section"] + ".")
    if exp.get("heading_contains"):
        return exp["heading_contains"].lower() in (r.get("heading") or "").lower()
    if exp.get("label"):  # exact label, so "Algorithm 5.1" does not match "Algorithm 5.10"
        return exp["label"].lower() in [x.strip().lower() for x in (r.get("labels") or "").split(";")]
    return True


def _matches(r: dict, expect) -> bool:
    """expect is one expectation or a list of alternatives."""
    return any(_hit(r, e) for e in (expect if isinstance(expect, list) else [expect]))


def _lang(name: str) -> str:
    return {".py": "python", ".cpp": "cpp", ".c": "c", ".jl": "julia", ".m": "matlab", ".f90": "fortran",
            ".r": "r", ".R": "r", ".rs": "rust"}.get(Path(name).suffix, "")


def retrieval(args) -> dict:
    """Returns {mode: {"recall1": .., "recall5": .., "n": ..}} and writes a report."""
    tests = _load(Path(args.file) if getattr(args, "file", None) else TESTS / "retrieval.jsonl")
    modes = [m.strip() for m in getattr(args, "modes", "auto,theory").split(",") if m.strip()]
    bad = [m for m in modes if m not in MODES]
    if bad:
        raise SystemExit(f"unknown mode(s) {', '.join(bad)}: use auto, theory or both")
    _warm(with_llm="theory" in modes)
    if "theory" in modes and llm.query_backend() is None:
        modes = ["auto"]
        print("No language model writes queries here, so the shortcuts search straight from the code, as below.")
    report = [f"# Retrieval report {datetime.now():%Y-%m-%d %H:%M}\n",
              f"Search: {search.method()}. PDFs read with: {', '.join(sorted({s['engine'] for s in store.sources()}))}.\n"]
    scores = {}
    labels = {"auto": "direct from code (auto)"}
    if "theory" in modes:
        labels["theory"] = f"query written by {llm.query_backend().label} (theory)"
    for mode in modes:
        r1 = r5 = 0
        lat = []
        misses = []
        fallbacks = 0
        for t in tests:
            code, fname = _code(t)
            t0 = time.perf_counter()
            final = None
            for ev in engine.run(mode, code, fname, _lang(fname)):
                if ev["type"] == "results" and ev["stage"] == "final":
                    final = ev
                elif ev["type"] == "note":  # the query model did not answer: these are the results from the code
                    fallbacks += 1
            lat.append((time.perf_counter() - t0) * 1000)
            got = final["results"] if final else []
            hits = [_matches(r, t["expect"]) for r in got[:5]]
            r1 += bool(hits[:1] and hits[0])
            r5 += any(hits)
            if not any(hits):
                misses.append((t["name"], final["query"] if final else "", [r["citation"] for r in got[:3]]))
        n = len(tests)
        scores[mode] = {"recall1": r1, "recall5": r5, "n": n}
        line = (f"## {labels[mode]}\nrecall@1 {r1}/{n} ({100 * r1 / n:.0f}%), recall@5 {r5}/{n} ({100 * r5 / n:.0f}%), "
                f"median {statistics.median(lat):.0f} ms, worst {max(lat):.0f} ms\n")
        if fallbacks:
            line += (f"The query model did not answer for {fallbacks} of {n} tests: their results come from the "
                     "code alone, as in auto mode.\n")
        print(line)
        report.append(line)
        for name, q, top in misses:
            report.append(f"- MISS {name}: query `{q[:120]}` top: {top}")
        report.append("")
    _write("retrieval", "\n".join(report))
    return scores


def _norm(s: str) -> str:
    s = re.sub(r"\\(left|right|,|;|!|quad|qquad)", "", s)
    return re.sub(r"\s+", "", s)


def equation_problems(answer: str, results: list[dict]) -> list[str]:
    source = _norm(" ".join(r["text"] for r in results))
    display = re.findall(r"\$\$(.+?)\$\$", answer, re.S)
    rest = re.sub(r"\$\$.+?\$\$", " ", answer, flags=re.S)
    # Pair inline $...$ left to right whatever their length, then skip short ones like $m$: requiring
    # 8+ characters inside the pattern paired the closing $ of "$m$" with the next opening $ and
    # flagged the plain words in between as an equation.
    inline = [e for e in re.findall(r"\$([^$\n]+?)\$", rest) if len(e) >= 8]
    return [e.strip() for e in display + inline if _norm(e) not in source]


def _answer(t: dict, backend) -> dict:
    code, fname = _code(t)
    llm_explain = llm.explain_backend
    llm.explain_backend = lambda: (backend, None)
    try:
        mode = "ask" if t.get("question") and not code.strip() else "explain"
        text, results, timings = "", [], {}
        for ev in engine.run(mode, code, fname, _lang(fname), t.get("question", "")):
            if ev["type"] == "results" and ev["stage"] == "final":
                results = ev["results"]
            elif ev["type"] == "token":
                text += ev["text"]
            elif ev["type"] == "done":
                timings = ev.get("timings", {})
            elif ev["type"] in ("error", "note"):
                text += f"\n[{ev['type']}] {ev['text']}"
    finally:
        llm.explain_backend = llm_explain
    return {"text": text, "results": results, "timings": timings,
            "bad_equations": equation_problems(text, results)}


def explain(args) -> None:
    tests = _load(Path(args.file) if getattr(args, "file", None) else TESTS / "explain.jsonl")
    _warm()
    variants = []
    for v in getattr(args, "compare", None) or [None]:
        if v is None:
            b, _ = llm.explain_backend()
            if b is None:
                raise SystemExit('[llm] explain_backend is "none": there is nothing to measure')
            variants.append((b.label, b, None))
        elif v == "claude":
            variants.append((llm.CLAUDE.model, llm.CLAUDE, None))
        else:
            variants.append((f"local {v}", llm.OLLAMA, v))
    report = [f"# Explain report {datetime.now():%Y-%m-%d %H:%M}\n"]
    original_model = llm.OLLAMA.model
    for t in tests:
        report.append(f"## {t['name']}\n")
        if t.get("question"):
            report.append(f"Question: {t['question']}\n")
        for label, backend, model in variants:
            if backend is llm.CLAUDE and llm.CLAUDE.why_unavailable():
                report.append(f"### {label}: skipped ({llm.CLAUDE.why_unavailable()})\n")
                print(f"{t['name']} / {label}: skipped ({llm.CLAUDE.why_unavailable()})")
                continue
            if model:
                llm.OLLAMA.model = model
            a = _answer(t, backend)
            llm.OLLAMA.model = original_model
            first = a["timings"].get("first_token_ms", "?")
            report.append(f"### {label} (first words {first} ms)\n\n{a['text'].strip()}\n")
            report.append("Passages: " + "; ".join(f"[{i}] {r['citation']}" for i, r in enumerate(a["results"], 1)))
            if a["bad_equations"]:
                report.append("\n**Equations not found verbatim in the passages:**")
                report += [f"- `{e[:200]}`" for e in a["bad_equations"]]
            report.append("")
            print(f"{t['name']} / {label}: {len(a['text'])} chars, {len(a['bad_equations'])} flagged equation(s)")
    if llm.month_spend():
        report.append(f"\nClaude spend this month: ${llm.month_spend():.4f}")
    _write("explain", "\n".join(report))


def _write(kind: str, text: str) -> None:
    REPORTS.mkdir(parents=True, exist_ok=True)
    p = REPORTS / f"{kind}-{datetime.now():%Y%m%d-%H%M%S}.md"
    p.write_text(text, encoding="utf-8")
    print(f"report: {p}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m rlib.evaluate")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("retrieval")
    r.add_argument("--file", help="test file (default tests/retrieval.jsonl)")
    r.add_argument("--modes", default="auto,theory",
                   help="auto (search straight from the code), theory (model-written query), or auto,theory")
    e = sub.add_parser("explain")
    e.add_argument("--file", help="test file (default tests/explain.jsonl)")
    e.add_argument("--compare", nargs="+", help="ollama model names and/or 'claude'")
    args = ap.parse_args(argv)
    store.init()
    try:
        {"retrieval": retrieval, "explain": explain}[args.cmd](args)
    finally:
        llm.OLLAMA.stop()  # only stops an Ollama this run started; one the server started is left alone


if __name__ == "__main__":
    main()
