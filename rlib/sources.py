"""Names, titles and printed page numbers for citations, kept in library/sources.toml.

Each [[source]] entry applies to every indexed PDF whose path contains `match` (not case-sensitive), so one
entry can cover a folder of chapter files. Entries are applied after each ingest and when you run
'python -m rlib sources'; when several match, later entries win. Fields you leave out are not changed."""
from __future__ import annotations

import tomllib

from . import config, store

FIELDS = ("short", "title", "authors", "year", "kind", "page_offset")

TEMPLATE = """\
# Names and page numbers for citations. After editing, run:  python -m rlib sources
#
# Each [[source]] applies to every PDF in the library whose path contains `match` (not case-sensitive),
# so one entry can cover a whole folder of chapter files. When several match, later entries win.
# Leave out what you don't want to change. Example (remove the # signs):
#
# [[source]]
# match = "my-textbook.pdf"        # part of the PDF's file name or folder
# short = "Smith"                  # how citations name it: "Smith, §2.1, p. 87"
# title = "A Textbook of Numerical Methods (2nd ed.)"
# authors = "J. Smith and A. Jones"
# year = "2020"
# kind = "book"                    # "book" or "paper"
# page_offset = 14                 # PDF page minus printed page: printed page 1 is PDF page 15
"""


def entries() -> list[dict]:
    """The [[source]] entries of library/sources.toml, checked. Raises ValueError with the reason."""
    p = config.paths()["sources"]
    if not p.exists():
        return []
    try:
        with open(p, "rb") as f:
            data = tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"{p} is not valid TOML: {e}") from e
    out = []
    for i, e in enumerate(data.get("source", []), 1):
        if not str(e.get("match", "")).strip():
            raise ValueError(f"{p}: entry {i} has no match")
        unknown = set(e) - set(FIELDS) - {"match"}
        if unknown:
            raise ValueError(f"{p}: entry {i} has unknown field(s): {', '.join(sorted(unknown))}")
        if "kind" in e and e["kind"] not in ("book", "paper"):
            raise ValueError(f'{p}: entry {i}: kind must be "book" or "paper"')
        if "page_offset" in e and (isinstance(e["page_offset"], bool) or not isinstance(e["page_offset"], int)):
            raise ValueError(f"{p}: entry {i}: page_offset must be a whole number")
        out.append(e)
    return out


def fields_for(path: str, rules: list[dict]) -> dict:
    """The fields the entries give a PDF at `path`."""
    where = path.replace("\\", "/").lower()
    found: dict = {}
    for e in rules:
        if str(e["match"]).replace("\\", "/").lower() in where:
            found.update({k: e[k] for k in FIELDS if k in e})
    if "year" in found:
        found["year"] = str(found["year"])
    return found


def apply(source_ids: list[int] | None = None) -> int:
    """Apply the entries to the given sources (all if None). Returns how many sources they changed."""
    rules = entries()
    if not rules:
        return 0
    n = 0
    for s in store.sources():
        if source_ids is not None and s["id"] not in source_ids:
            continue
        found = fields_for(s["path"], rules)
        if found:
            store.update_source(s["id"], **found)
            n += 1
    return n


def write_template() -> bool:
    """Create library/sources.toml with the instructions above if it does not exist. True if made."""
    p = config.paths()["sources"]
    if p.exists():
        return False
    p.write_text(TEMPLATE, encoding="utf-8")
    return True
