"""Command line. Run it with the app's Python: .venv\\Scripts\\python on Windows, .venv/bin/python elsewhere.

  python -m rlib init                          make config.toml: a few questions about your research
  python -m rlib demo                          put a small sample PDF in library/inbox to try things on
  python -m rlib ingest [PDF or folder ...]    ingest the inbox, or copy the given PDFs in and ingest them
  python -m rlib list                          list sources with their ids
  python -m rlib edit ID [--short Smith] [--title ..] [--authors ..] [--year ..] [--kind book|paper]
                         [--pdf-page 100 --printed-page 88]   (sets the page offset for citations)
  python -m rlib sources                       apply library/sources.toml (names, page offsets) to the index
  python -m rlib remove ID
  python -m rlib reindex [ID]                  re-chunk and re-embed (after changing model or chunk size)
  python -m rlib compare PDF [--pages 5]       write marker and pymupdf conversions side by side
  python -m rlib search "query text"
  python -m rlib prompts                       copy the prompts to prompts/ so you can edit them
  python -m rlib pull MODEL                    download an Ollama model (e.g. qwen3.5:9b)
  python -m rlib claude-code                   make the library available to Claude Code (MCP server)
  python -m rlib usage                         Claude spend by month (only if you use Claude)
  python -m rlib serve                         run the server (VS Code starts it for you)
  python -m rlib doctor                        check Python, GPU, Ollama, models, settings and server
"""
from __future__ import annotations

import argparse
import json
import logging
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, config, store


def _pdfs(items: list[str]) -> list[Path]:
    out = []
    for it in items:
        p = Path(it)
        if p.is_dir():
            out += sorted(p.rglob("*.pdf"))
        elif p.suffix.lower() == ".pdf" and p.exists():
            out.append(p)
        else:
            print(f"skipping {it}: not a PDF or folder")
    return out


def _claude_cli() -> str | None:
    """The Claude Code command line: on PATH, from the native installer, or inside the VS Code extension."""
    import glob

    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    exe = "claude.exe" if sys.platform == "win32" else "claude"
    candidates = [home / ".local" / "bin" / exe, home / ".claude" / "local" / exe]
    pattern = home / ".vscode" / "extensions" / "anthropic.claude-code-*" / "resources" / "native-binary" / exe
    candidates += [Path(p) for p in sorted(glob.glob(str(pattern)), reverse=True)]
    return next((str(c) for c in candidates if c.is_file()), None)


def add_to_claude_code() -> int:
    venv_py = config.ROOT / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    py = venv_py if venv_py.exists() else Path(sys.executable)
    args = ["mcp", "add", "research-library", "-s", "user", "--", str(py), str(config.ROOT / "run_mcp.py")]
    cli = _claude_cli()
    if not cli:
        cmd = ["claude", *args]
        print("Claude Code was not found. Install it, then run:\n  "
              + (subprocess.list2cmdline(cmd) if sys.platform == "win32" else shlex.join(cmd)))
        return 1
    # Replace an older registration (for example from another folder) instead of failing on the name.
    subprocess.run([cli, "mcp", "remove", "research-library", "-s", "user"], capture_output=True)
    ok = subprocess.run([cli, *args]).returncode == 0
    print("Added. In Claude Code, run /mcp to check that research-library is connected." if ok
          else "Could not register the server with Claude Code (see the message above).")
    return 0 if ok else 1


def doctor() -> None:
    import os

    import httpx

    from . import llm
    from .ollama_paths import find_ollama, has_model

    cfg = config.load()
    print("Research Library", __version__, "| Python", sys.version.split()[0])
    print("settings:", config.config_file())
    profile = cfg["profile"]
    own = sorted(p.stem for p in config.paths()["prompts"].glob("*.txt"))
    print("field:", profile.get("field"), "| language:", profile.get("language"),
          "| your own prompts:", ", ".join(own) or "none")
    try:
        import torch

        from . import embed

        cuda = torch.cuda.is_available()
        print("torch", torch.__version__, "| CUDA", cuda, "|", torch.cuda.get_device_name(0) if cuda else "no NVIDIA GPU")
        print("search models:", cfg["embed"]["model"], "+", cfg["embed"]["reranker"] or "no reranker",
              "on", embed._device())
    except ImportError:
        print("torch: NOT INSTALLED (run setup.bat or ./setup.sh)")
    o = cfg["ollama"]
    models = o["models_dir"]
    if o["exe"] == "auto":
        exe, found = find_ollama(o["model"], o.get("search_folders") or [])
        models = models or found
        shown = exe or "NOT FOUND: install it from https://ollama.com"
    else:
        shown = o["exe"] or 'not started by the app (exe = ""): you run Ollama yourself'
    print("ollama:", shown)
    print("models folder:", models or "(Ollama's default)", "| has", o["model"], ":",
          has_model(models, o["model"]) if models else "unknown")
    print("ollama running at", o["url"], ":", llm.OLLAMA.reachable())
    print("explain backend:", cfg["llm"]["explain_backend"], "| ANTHROPIC_API_KEY set:",
          bool(os.environ.get("ANTHROPIC_API_KEY")), f"| Claude spend this month ${llm.month_spend():.4f}")
    srv = cfg["server"]
    try:
        h = httpx.get(f"http://{srv['host']}:{srv['port']}/health", timeout=1).json()
        print("server: running |", h["sources"], "sources,", h["chunks"], "chunks")
    except httpx.HTTPError:
        print("server: not running")
    print("library:", len(store.sources()), "sources in", config.paths()["library"])


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m rlib", description="Research Library")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="make config.toml")
    i.add_argument("--yes", action="store_true", help="take the defaults without asking")
    i.add_argument("--force", action="store_true", help="replace an existing config.toml")
    i.add_argument("--field"); i.add_argument("--language"); i.add_argument("--model")
    sub.add_parser("demo", help="put a sample PDF in the inbox")
    a = sub.add_parser("ingest"); a.add_argument("paths", nargs="*"); a.add_argument("--engine")
    sub.add_parser("list")
    e = sub.add_parser("edit"); e.add_argument("id", type=int)
    for f in ("short", "title", "authors", "year", "kind"):
        e.add_argument("--" + f)
    e.add_argument("--pdf-page", type=int); e.add_argument("--printed-page", type=int)
    sub.add_parser("sources", help="apply library/sources.toml")
    r = sub.add_parser("remove"); r.add_argument("id", type=int)
    ri = sub.add_parser("reindex"); ri.add_argument("id", type=int, nargs="?")
    c = sub.add_parser("compare"); c.add_argument("pdf"); c.add_argument("--pages", type=int, default=5)
    s = sub.add_parser("search"); s.add_argument("query"); s.add_argument("-k", type=int, default=5)
    sub.add_parser("prompts", help="copy the prompts to prompts/ for editing")
    pl = sub.add_parser("pull"); pl.add_argument("model")
    sub.add_parser("claude-code", help="add the library to Claude Code as an MCP server")
    sub.add_parser("usage")
    sub.add_parser("serve")
    sub.add_parser("doctor")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Titles and passages hold characters (ﬁ, Greek, maths) that a piped Windows console (cp1252)
        # cannot encode; replace them rather than crash 'list' or 'search' half-way.
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.cmd == "init":
        from . import wizard

        wizard.run(interactive=not args.yes, force=args.force, field=args.field, language=args.language,
                   model=args.model)
        return
    if args.cmd == "claude-code":
        sys.exit(add_to_claude_code())
    try:
        store.init()
    except config.ConfigError as ex:
        sys.exit(str(ex))

    if args.cmd == "demo":
        from . import demo

        have = [x for x in store.sources() if Path(x["path"]).name == demo.FILE_NAME]
        if have:
            print(f"The demo notes are already in your library (source {have[0]['id']}).")
        else:
            print(f"Wrote {demo.build()}")
            print("Ingest it with 'python -m rlib ingest' (a running server picks it up by itself within 10 s).")
        print("Then open demo/code/metropolis.py in VS Code and press Ctrl+Alt+T. To measure retrieval on it:\n"
              "  python -m rlib.evaluate retrieval --file demo/retrieval.jsonl")

    elif args.cmd == "ingest":
        from . import ingest

        if not args.paths:
            ids = ingest.scan_inbox()
            print(f"ingested {len(ids)} new source(s)")
            return
        staging = config.paths()["staging"]
        for pdf in _pdfs(args.paths):
            in_place = ingest.library_kind(pdf) is not None  # already in library/books or library/papers
            target = pdf
            if not in_place:
                target = staging / pdf.name
                shutil.copy2(pdf, target)
            try:
                sid = ingest.ingest_file(target, engine=args.engine)
                print(f"{pdf.name}: " + (f"source {sid}" if sid else "already in library"))
            except Exception as ex:
                print(f"{pdf.name}: FAILED: {ex}" + ("" if in_place else " (file moved to library/failed)"))

    elif args.cmd == "list":
        rows = store.sources()
        if not rows:
            print("library is empty: drop PDFs into", config.paths()["inbox"], "(or run 'python -m rlib demo')")
        for x in rows:
            off = "?" if x["page_offset"] is None else x["page_offset"]
            print(f"{x['id']:>4}  {x['kind']:<5} {x['short']:<24} {x['chunks']:>5} chunks  "
                  f"offset {off:<4} {x['title'][:60]}")

    elif args.cmd == "edit":
        fields = {f: getattr(args, f) for f in ("short", "title", "authors", "year", "kind")}
        if args.pdf_page is not None and args.printed_page is not None:
            fields["page_offset"] = args.pdf_page - args.printed_page
        store.update_source(args.id, **fields)
        print("updated")

    elif args.cmd == "sources":
        from . import sources

        if sources.write_template():
            print(f"Made {config.paths()['sources']}. Add an entry for each book or paper (the file shows "
                  "how), then run this again.")
            return
        try:
            n = sources.apply()
        except ValueError as ex:
            sys.exit(str(ex))
        print(f"updated {n} source(s)")

    elif args.cmd == "remove":
        store.remove_source(args.id)
        print("removed from index (the PDF stays in the library folder)")

    elif args.cmd == "reindex":
        from . import ingest

        ingest.reindex(args.id)

    elif args.cmd == "compare":
        from . import convert

        pdf = Path(args.pdf)
        out = config.paths()["library"] / "compare"
        out.mkdir(exist_ok=True)
        for eng in ("pymupdf", "marker"):
            try:
                pages = convert.convert(pdf, engine=eng, max_pages=args.pages)
            except Exception as ex:
                print(f"{eng}: failed ({ex})")
                continue
            text = "\n\n".join(f"<!-- PDF page {p.number} -->\n{p.text}" for p in pages)
            dest = out / f"{pdf.stem}.{eng}.md"
            dest.write_text(text, encoding="utf-8")
            maths = text.count("$")
            print(f"{eng:8} {len(text):>7} chars, {maths:>4} '$' signs (LaTeX maths) -> {dest}")
        print("Open both files and compare the equations with the PDF.")

    elif args.cmd == "search":
        from .search import search

        res = search(args.query, k=args.k)
        for n, hit in enumerate(res["results"], 1):
            print(f"[{n}] {hit['citation']}  ({hit['score']})\n    {hit['heading']}\n    "
                  f"{hit['text'][:200].replace(chr(10), ' ')}...\n")
        print(res["timings"])

    elif args.cmd == "prompts":
        from . import prompts

        written = prompts.export()
        folder = config.paths()["prompts"]
        print(f"Wrote {len(written)} prompt(s) to {folder}." if written else f"Your prompts are in {folder}.")
        print("Edit them there: they are read on every request. {field} and {language} are filled in from "
              "config.toml. Delete a file to go back to the default.")

    elif args.cmd == "pull":
        import httpx

        from . import llm

        try:
            llm.OLLAMA.ensure_running()
        except llm.BackendError as ex:
            sys.exit(str(ex))
        print(f"pulling {args.model} through {llm.OLLAMA.url} ...")
        last = ""
        with httpx.stream("POST", llm.OLLAMA.url + "/api/pull", json={"model": args.model},
                          timeout=None) as resp:
            for line in resp.iter_lines():
                if not line:
                    continue
                ev = json.loads(line)
                msg = ev.get("status", "") or ev.get("error", "")
                if ev.get("total"):
                    msg += f" {100 * ev.get('completed', 0) / ev['total']:.0f}%"
                if msg != last:
                    print(msg)
                    last = msg
        llm.OLLAMA.stop()
        if args.model != config.load()["ollama"]["model"]:
            print(f'Set [ollama] model = "{args.model}" in config.toml to use it.')

    elif args.cmd == "usage":
        from . import llm

        print(json.dumps(llm.usage(), indent=2) or "{}")

    elif args.cmd == "doctor":
        doctor()

    elif args.cmd == "serve":
        from .server import main as serve

        serve()


if __name__ == "__main__":
    main(sys.argv[1:])
