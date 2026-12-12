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
                         [--engine marker]     read the PDFs again with Marker, for LaTeX equations (full version)
  python -m rlib compare PDF [--pages 5]       write marker and pymupdf conversions side by side
  python -m rlib search "query text"
  python -m rlib prompts                       copy the prompts to prompts/ so you can edit them
  python -m rlib pull MODEL                    download an Ollama model (e.g. qwen3.5:9b)
  python -m rlib vscode                        put the extension into VS Code (setup does this)
  python -m rlib claude-code                   make the library available to Claude Code (MCP server)
  python -m rlib usage                         Claude spend by month (only if you use Claude)
  python -m rlib serve                         run the server (VS Code starts it for you)
  python -m rlib stop                          stop the server
  python -m rlib doctor                        what is installed and used: search, PDFs, Ollama, settings, server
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
            out += sorted(q for q in p.rglob("*") if q.suffix.lower() == ".pdf" and q.is_file())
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


def _server() -> dict | None:
    """What this library's server says about itself, or None if it is not running."""
    import httpx

    srv = config.load()["server"]
    try:
        h = httpx.get(f"http://{srv['host']}:{srv['port']}/health", timeout=1).json()
    except (httpx.HTTPError, ValueError):
        return None
    return h if h.get("library") == str(config.paths()["library"]) else None  # not that of another copy of the app


def doctor() -> None:
    import os

    from . import convert, embed, llm, search
    from .ollama_paths import find_ollama, has_model

    cfg = config.load()
    full = embed.installed()
    print("Research Library", __version__, "|", "full" if full else "small", "version | Python", sys.version.split()[0])
    print("settings:", config.config_file())
    profile = cfg["profile"]
    own = sorted(p.stem for p in config.paths()["prompts"].glob("*.txt"))
    print("field:", profile.get("field"), "| language:", profile.get("language"),
          "| your own prompts:", ", ".join(own) or "none")
    if full:
        import torch

        cuda = torch.cuda.is_available()
        print("torch", torch.__version__, "| CUDA", cuda, "|", torch.cuda.get_device_name(0) if cuda else "no NVIDIA GPU")
    how, reader = search.method(), convert.engine()
    print("search: by", f"keywords, then {cfg['embed']['model']} and {cfg['embed']['reranker'] or 'no reranker'} on "
          f"{embed.device()}" if how == "models" else "keywords")
    print("PDFs: read by", "Marker (equations as LaTeX)" if reader == "marker" else "PyMuPDF (equations as plain text)")
    writer = llm.query_backend()
    print("search queries: from the words in your code" + (f", then by {writer.label}" if writer else ""))
    o = cfg["ollama"]
    exe, models = o["exe"], o["models_dir"]
    if exe == "auto":
        exe, found = find_ollama(o["model"], o.get("search_folders") or [])
        models = models or found
        print("ollama:", exe or 'not found (only Explain and Ask need it: see README.md, "Written explanations")')
    else:
        print("ollama:", exe or 'not started by the app (exe = ""): you run Ollama yourself')
    if exe:
        print("models folder:", models or "(Ollama's default)", "| has", o["model"], ":",
              has_model(models, o["model"]) if models else "unknown")
    print("ollama running at", o["url"], ":", llm.OLLAMA.reachable())
    print("explain backend:", cfg["llm"]["explain_backend"], "| ANTHROPIC_API_KEY set:",
          bool(os.environ.get("ANTHROPIC_API_KEY")), f"| Claude spend this month ${llm.month_spend():.4f}")
    h = _server()
    print(f"server: running | {h['sources']} sources, {h['chunks']} chunks" if h else "server: not running")
    rows = store.sources()
    print("library:", len(rows), "sources in", config.paths()["library"])
    plain = sum(s["engine"] == "pymupdf" for s in rows)
    if plain and reader == "marker":
        print(f"  {plain} of them were read by PyMuPDF. 'python -m rlib reindex --engine marker' reads every PDF again "
              "with Marker, for equations in LaTeX (a few seconds a page).")
    if how == "models" and (left := len(store.without_vectors())):
        print(f"  {left} passages were added without the search models: the server prepares them when it starts.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="python -m rlib", description="Research Library")
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="make config.toml")
    i.add_argument("--yes", action="store_true", help="take the defaults without asking")
    i.add_argument("--force", action="store_true", help="replace an existing config.toml")
    i.add_argument("--field"); i.add_argument("--language"); i.add_argument("--model")
    sub.add_parser("demo", help="put a sample PDF in the inbox")
    a = sub.add_parser("ingest", help="add PDFs or folders of PDFs (without a name: those in the inbox)")
    a.add_argument("paths", nargs="*"); a.add_argument("--engine", help="marker or pymupdf")
    sub.add_parser("list", help="show the books and papers with their ids")
    e = sub.add_parser("edit", help="correct a title, author, year or the page numbers")
    e.add_argument("id", type=int, help="the id that 'list' shows")
    e.add_argument("--short", help="the name in citations")
    for f in ("title", "authors", "year"):
        e.add_argument("--" + f)
    e.add_argument("--kind", choices=("book", "paper"))
    e.add_argument("--pdf-page", type=int, help="a page as the PDF viewer counts it, together with")
    e.add_argument("--printed-page", type=int, help="the number printed on that page")
    sub.add_parser("sources", help="apply library/sources.toml")
    r = sub.add_parser("remove", help="take a book or paper out of the index (the PDF stays)")
    r.add_argument("id", type=int)
    ri = sub.add_parser("reindex", help="build the index again from the converted text")
    ri.add_argument("id", type=int, nargs="?", help="only this one")
    ri.add_argument("--engine", help="read the PDFs again, with marker or pymupdf")
    c = sub.add_parser("compare", help="convert a few pages with each converter, to choose one")
    c.add_argument("pdf"); c.add_argument("--pages", type=int, default=5, help="how many pages (default: 5)")
    s = sub.add_parser("search", help="search from the command line")
    s.add_argument("query"); s.add_argument("-k", type=int, default=5, help="how many passages (default: 5)")
    sub.add_parser("prompts", help="copy the prompts to prompts/ for editing")
    pl = sub.add_parser("pull", help="download a language model with Ollama"); pl.add_argument("model")
    sub.add_parser("vscode", help="put the extension into VS Code")
    sub.add_parser("claude-code", help="add the library to Claude Code as an MCP server")
    sub.add_parser("usage", help="show what Claude has cost, by month")
    sub.add_parser("serve", help="run the server (VS Code does this for you)")
    sub.add_parser("stop", help="stop the server")
    sub.add_parser("doctor", help="check the settings, the models and the library")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Titles and passages hold characters (ﬁ, Greek, maths) that a piped Windows console (cp1252)
        # cannot encode; replace them rather than crash 'list' or 'search' half-way.
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # not a line for every request

    if args.cmd == "init":
        from . import wizard

        wizard.run(interactive=not args.yes, force=args.force, field=args.field, language=args.language,
                   model=args.model)
        return
    if args.cmd == "vscode":
        from . import vscode

        sys.exit(vscode.install())
    if args.cmd == "claude-code":
        sys.exit(add_to_claude_code())
    try:
        store.init()
        _run(args)
    except config.ConfigError as ex:
        sys.exit(str(ex))


def _check_id(sid: int) -> None:
    if all(s["id"] != sid for s in store.sources()):
        sys.exit(f"There is no source {sid}: 'python -m rlib list' shows the ids.")


def _run(args) -> None:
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
            if config.load()["server"]["watch_inbox"] and (h := _server()):  # the two would get in each other's way
                print("The server is running and adds the PDFs in the inbox by itself, one after the other. "
                      f"'python -m rlib list' shows what is in the library ({h['sources']} source(s) now).")
                return
            ids = ingest.scan_inbox()
            print(f"ingested {len(ids)} new source(s)")
            return
        staging = config.paths()["staging"]
        for pdf in _pdfs(args.paths):
            target, copied = pdf, False
            try:
                if ingest.library_kind(pdf) is None:  # otherwise it is already in library/books or library/papers
                    target = staging / pdf.name
                    shutil.copy2(pdf, target)
                    copied = True
                sid = ingest.ingest_file(target, engine=args.engine)
                print(f"{pdf.name}: " + (f"source {sid}" if sid else "already in library"))
            except Exception as ex:
                print(f"{pdf.name}: FAILED: {ex}" + (" (a copy is in library/failed)" if copied and not target.exists() else ""))

    elif args.cmd == "list":
        rows = store.sources()
        if not rows:
            print("library is empty: drop PDFs into", config.paths()["inbox"], "(or run 'python -m rlib demo')")
        for x in rows:
            off = "?" if x["page_offset"] is None else x["page_offset"]
            print(f"{x['id']:>4}  {x['kind']:<5} {x['short']:<24} {x['chunks']:>5} chunks  "
                  f"offset {off:<4} {x['title'][:60]}")

    elif args.cmd == "edit":
        _check_id(args.id)
        fields = {f: getattr(args, f) for f in ("short", "title", "authors", "year", "kind")}
        if (args.pdf_page is None) != (args.printed_page is None):
            sys.exit("Give both --pdf-page (as the PDF viewer counts) and --printed-page (the number on that page).")
        if args.pdf_page is not None:
            fields["page_offset"] = args.pdf_page - args.printed_page
        if all(v is None for v in fields.values()):
            sys.exit("Say what to change: 'python -m rlib edit --help' lists it.")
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
        _check_id(args.id)
        store.remove_source(args.id)
        print("removed from index (the PDF stays in the library folder)")

    elif args.cmd == "reindex":
        from . import ingest

        if args.id is not None:
            _check_id(args.id)
        failed = ingest.reindex(args.id, args.engine)
        if failed:
            sys.exit(f"{len(failed)} failed and stayed as before: {', '.join(failed)}")

    elif args.cmd == "compare":
        from . import convert

        pdf = Path(args.pdf)
        if not pdf.is_file():
            sys.exit(f"There is no file {pdf}.")
        out = config.paths()["library"] / "compare"
        out.mkdir(exist_ok=True)
        made = 0
        for eng in ("pymupdf", "marker"):
            try:
                pages = convert.convert(pdf, eng, max_pages=args.pages)
            except Exception as ex:
                print(f"{eng}: failed ({ex})")
                continue
            text = "\n\n".join(f"<!-- PDF page {p.number} -->\n{p.text}" for p in pages)
            dest = out / f"{pdf.stem}.{eng}.md"
            dest.write_text(text, encoding="utf-8")
            maths = text.count("$")
            print(f"{eng:8} {len(text):>7} chars, {maths:>4} '$' signs (LaTeX maths) -> {dest}")
            made += 1
        if made == 2:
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

        used = llm.usage()
        print(json.dumps(used, indent=2) if used else "Claude has not been used yet.")

    elif args.cmd == "doctor":
        doctor()

    elif args.cmd == "stop":
        import httpx

        srv = config.load()["server"]
        try:
            httpx.post(f"http://{srv['host']}:{srv['port']}/shutdown", timeout=5)
            print("Server stopping.")
        except httpx.HTTPError:
            print("Server was not running.")

    elif args.cmd == "serve":
        from .server import main as serve

        serve()


if __name__ == "__main__":
    main(sys.argv[1:])
