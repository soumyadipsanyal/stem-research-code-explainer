"""The pages themselves, for the view beside the code: drawing one, saying what on it code can be linked to, and finding
the page that a saved link means.

Saved links are kept with the code (see vscode-extension/links.js), where other people read them too. So a link says
which book or paper it means by title, authors, DOI and number of pages, not by its place in this library, and it has
nothing of the text but a section's heading."""
from __future__ import annotations

import base64
import re

import pymupdf

from . import config, ingest, store, textlayer

WIDEST = 3000  # pixels

# A numbered item at the start of a line: "Theorem 2.3. Let ...", "**Algorithm 1.1** metropolis-step.", "FIG. 4. Energy ..."
ITEM = re.compile(r"^(?P<lead>(?:<[^>\n]*>|[^\w\n(])*)(?P<kind>(?i:algorithm|alg\.|theorem|lemma|proposition|definition|corollary|"
                  r"exercise|example|table|figure|fig\.))\s+(?P<number>(?:\d+|[A-Z])(?:\.\d+)*|[IVX]+)(?!\w)(?P<rest>.*)$", re.M)
KINDS = {"alg.": "Algorithm", "figure": "Fig."}
# An equation's number: \tag{2.14} from Marker, or at the end of a line: (2.14)
NUMBER = re.compile(r"\\tag\{\(?([^{}()]+)\)?\}|^(?P<line>.*)\(((?:[A-Z]\.?)?\d+(?:\.\d+)*[a-z]?)\)[\s$]*$", re.M)
FORMULA = re.compile(r"[=<>≤≥≠≈≃∼∝≡→←∑∫∏√+−]|\\[a-z]+")


class NotThere(LookupError):
    """The page cannot be shown. The message says why, for the person who wanted to see it."""


# ---------------------------------------------------------------- what is on a page

def items(text: str) -> list[str]:
    """The numbered things in a passage or page that code can be linked to: "eq. (2.14)", "Algorithm 1.1", "Theorem 2.3".
    Only where they stand, not where a sentence mentions them, as far as the text shows it."""
    found: dict[str, int] = {}
    for m in ITEM.finditer(text):
        named = re.match(r"\s+[\w-]+(?:\([\w-]+\))?\.", m["rest"])  # Algorithm 1.1 metropolis-step.
        if re.match(r"\s+[a-z]", m["rest"]) and not named and not set("*#") & set(m["lead"]):
            continue  # Theorem 2.3 implies that ...
        kind = KINDS.get(m["kind"].lower(), m["kind"].capitalize())
        found.setdefault(f"{kind} {m['number']}", m.start("kind"))
    for m in NUMBER.finditer(text):
        line = (m["line"] or "").strip()
        if m[3] and "." not in m[3] and line and not FORMULA.search(line):
            continue  # ... as was shown in (3)
        found.setdefault(f"eq. ({m[1] or m[3]})", m.start())
    return sorted(found, key=found.get)


def _reference(source: dict, passage: dict, first: int, last: int, item: str = "") -> dict:
    """What a saved link says about its page. Empty fields are left out."""
    cite = store.citation({**source, **passage, "page_start": first, "page_end": last})
    printed = first - source["page_offset"] if source["page_offset"] is not None else 0
    about = {"title": source["title"], "authors": source["authors"], "year": source["year"], "doi": source["doi"],
             "arxiv": source["arxiv"], "section": passage["section"], "heading": passage["heading_path"].split(" > ")[-1],
             "item": item, "page": max(printed, 0), "pdf_page": first, "pdf_pages": source["pages"]}
    return {"cite": f"{cite}, {item}" if item else cite, "source": {k: v for k, v in about.items() if v}}


def _choices(source: dict, passages: list[dict], pages: list[int]) -> list[dict]:
    """What code can be linked to on these pages: the passages' sections, and the numbered items in them."""
    texts = ingest.page_texts(source)
    where = {item: page for page in reversed(pages) for item in items(texts.get(page, ""))}  # the first page it is on
    out, seen = [], set()
    for p in passages:
        inside = [i for i in items(p["text"]) if i in where]
        heading = p["heading_path"].split(" > ")[-1]
        if p["heading_path"] not in seen and not any(heading.startswith(i) for i in inside):  # an algorithm box is its item
            first, last = max(p["page_start"], pages[0]), min(p["page_end"], pages[-1])
            out.append(_reference(source, p, first, last))
        out += [_reference(source, p, where[i], where[i], i) for i in inside if i not in seen]
        seen |= {p["heading_path"], *inside}
    return out or [_reference(source, {"section": "", "heading_path": ""}, pages[0], pages[0])]


def _marks(page: pymupdf.Page, item: str) -> list[list[float]]:
    """Where the item's number is on the page, as parts of its width and height. Numbers in sentences are left out if one
    stands by itself or at least ends its line, as an equation's number does, or begins it, as "Theorem 2.3" does."""
    kind, _, number = item.rpartition(" ")
    words = [(pymupdf.Rect(w[:4]), w[4].strip(".,;:*"), w[5:7]) for w in page.get_text("words")]
    found = []
    for i, (box, word, line) in enumerate(words):
        if word.strip("()") != number.strip("()"):
            continue
        if kind != "eq.":
            before = words[i - 1] if i else None
            if not before or KINDS.get(before[1].lower(), before[1].capitalize()).strip(".") != kind.strip("."):
                continue
            box, i = box | before[0], i - 1
        elif "(" not in word:
            continue
        level = [b for j, (b, _, _) in enumerate(words) if b not in box and min(b.y1, box.y1) - max(b.y0, box.y0) > 0.4 * box.height]
        left = min((box.x0 - b.x1 for b in level if b.x0 < box.x0), default=page.rect.width)
        right = min((b.x0 - box.x1 for b in level if b.x1 > box.x1), default=page.rect.width)
        left, right = left > 0.8 * box.height, right > 0.8 * box.height  # more than a space
        found.append(((left and right, right) if kind == "eq." else (left,), box))
    best = [box for how, box in found if how == max(how for how, _ in found)]
    size = page.rect
    turned = [box * page.rotation_matrix for box in best]
    return [[round(v, 4) for v in (b.x0 / size.width, b.y0 / size.height, b.x1 / size.width, b.y1 / size.height)] for b in turned]


# ---------------------------------------------------------------- showing a page

def _show(source: dict, page: int, choices: list[dict], item: str, width: int, sure: bool = True) -> dict:
    pdf = config.ROOT / source["path"]
    try:
        with textlayer.LOCK, textlayer.document(pdf) as doc:
            count = doc.page_count
            page = max(1, min(page, count))
            sheet = doc[page - 1]
            zoom = max(100, min(width, WIDEST)) / sheet.rect.width
            picture = sheet.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
            marks = _marks(sheet, item) if item else []
    except pymupdf.FileNotFoundError:
        raise NotThere(f"The PDF is not where it was when you added it: {pdf}") from None
    except RuntimeError as e:
        raise NotThere(f"{pdf.name}: {e}") from None
    return {"source": source["id"], "pdf": str(pdf), "title": source["title"], "authors": source["authors"], "year": source["year"],
            "page": page, "pages": count, "cite": store.citation({**source, "section": "", "page_start": page, "page_end": page}),
            "choices": choices, "marks": marks, "sure": sure, "png": base64.b64encode(picture).decode("ascii")}


def of_passage(chunk_id: int, width: int) -> dict:
    """The first page of a passage, with what the passage has to link to on all its pages."""
    p = store.get_chunks([chunk_id]).get(chunk_id)
    if not p:
        raise NotThere("This passage is not in the library any more. Search again.")
    source = store.source(p["source_id"])
    return _show(source, p["page_start"], _choices(source, [p], list(range(p["page_start"], p["page_end"] + 1))), "", width)


def of_page(source_id: int, page: int, width: int, item: str = "") -> dict:
    source = store.source(source_id)
    if not source:
        raise NotThere("This book or paper is not in the library any more. Search again.")
    page = max(1, min(page, source["pages"] or page))
    return _show(source, page, _choices(source, store.chunks_on(source_id, page), [page]), item, width)


# ---------------------------------------------------------------- from a saved link back to its page

def _plain(text) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "")).casefold().strip()


def _same(about: dict, source: dict, *fields: str) -> bool:
    return any(about.get(f) and _plain(about[f]) == _plain(source[f]) for f in fields)


def _may_be(about: dict, source: dict) -> bool:
    """Whether a link can mean this source: one DOI or arXiv number, or one title and nobody else's, or a file of the same
    length by the same people (a title can have been corrected since)."""
    if _same(about, source, "doi", "arxiv"):
        return True
    if _same(about, source, "title"):  # there is more than one "Statistical Mechanics"
        ours, theirs = ({w for w in _plain(a).split() if len(w) > 2} for a in (source["authors"], about.get("authors")))
        return not ours or not theirs or bool(ours & theirs)
    return source["pages"] == about.get("pdf_pages") and _same(about, source, "authors")


def _page_in(source: dict, about: dict) -> int | None:
    """The PDF page that a link means, in a source that may be another copy of the same book or paper."""
    page, printed, count = about.get("pdf_page") or 1, about.get("page"), source["pages"] or 0
    if count == about.get("pdf_pages"):
        return page
    if printed and source["page_offset"] is not None and 1 <= printed + source["page_offset"] <= count:
        return printed + source["page_offset"]
    section = store.section_pages(source["id"], about["section"]) if about.get("section") else []
    if about.get("item"):
        texts = ingest.page_texts(source)
        for p in [*section, *texts]:
            if about["item"] in items(texts.get(p, "")):
                return p
    return section[0] if section else None


def find(about: dict) -> tuple[dict, int | None, bool] | None:
    """The source that a saved link means, the page in it (None if that is not clear), and whether it surely is that page.
    None if this library does not have the book or paper."""
    found = []
    for s in filter(lambda s: _may_be(about, s), store.sources()):
        page = _page_in(s, about)
        # The chapters of a book can have the same title or DOI: the right one has the section on that page.
        here = bool(page) and about.get("section", "") in {c["section"] for c in store.chunks_on(s["id"], page)}
        found.append(((_same(about, s, "title"), here, s["pages"] == about.get("pdf_pages")), s, page))
    if not found:
        return None
    fits, source, page = max(found, key=lambda f: f[0])
    alone = [f[0] for f in found].count(fits) == 1
    return source, page, alone and fits[2] and (fits[0] or _same(about, source, "doi", "arxiv"))


def of_link(about: dict, width: int) -> dict:
    found = find(about)
    if not found:
        name = ", ".join(str(about[k]) for k in ("authors", "title", "year") if about.get(k)) or "This book or paper"
        ids = [f"{label} {about[k]}" for label, k in (("doi", "doi"), ("arXiv", "arxiv")) if about.get(k)]
        raise NotThere(f"{name} is not in your library{f' ({ids[0]})' if ids else ''}. Add the PDF to see the page here.")
    source, page, sure = found
    page = page or 1
    return _show(source, page, _choices(source, store.chunks_on(source["id"], page), [page]), about.get("item", ""), width, sure)
