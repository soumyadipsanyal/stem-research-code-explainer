"""PDF to page-tagged markdown.

Two engines:
  marker  - layout model + OCR on the GPU; equations come out as LaTeX ($...$, $$...$$).
  pymupdf - plain text layer, no OCR; fast fallback and good enough for born-digital papers.

Both return a list of Page(number, text) where number is the 1-based PDF page.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from . import config


@dataclass
class Page:
    number: int  # 1-based PDF page
    text: str


@dataclass
class Meta:
    title: str
    authors: str
    year: str
    arxiv: str
    doi: str
    pages: int
    kind: str  # "book" or "paper"


_MARKER = None  # (converter, text_from_rendered) cached after first load
_PAGE_SEP = re.compile(r"^\{(\d+)\}-{10,}\s*$", re.M)
# Chapter PDFs downloaded from Cambridge Core: "09.0_pp_80_160_Importance_sampling_Monte_Carlo_methods.pdf"
_CHAPTER = re.compile(r"^\d+(?:\.\d+)?_pp_([0-9ivxlcdm]+)_([0-9ivxlcdm]+)_(.+)$", re.I)


def chapter_info(pdf: Path) -> tuple[str, int, int] | None:
    """(chapter title, first printed page, last printed page) from a Cambridge-style chapter file name.
    Pages are 0 when the range is in roman numerals (front matter)."""
    m = _CHAPTER.match(pdf.stem)
    if not m:
        return None
    a, b = (int(x) if x.isdigit() else 0 for x in (m.group(1), m.group(2)))
    return m.group(3).replace("_", " ").strip(), a, b


def page_offset(pdf: Path, samples: int = 40) -> int | None:
    """PDF page minus printed page, so citations can show the book's own page numbers.
    From the file name for Cambridge chapter files (when the page count matches the range), otherwise from
    the PDF's page labels when they are numeric and agree on at least 80% of sampled pages. None if unsure."""
    doc = pymupdf.open(pdf)
    try:
        n = doc.page_count
        ch = chapter_info(pdf)
        if ch and ch[1] and ch[2] - ch[1] + 1 == n:
            return 1 - ch[1]
        idx = sorted({round(i * (n - 1) / max(min(samples, n) - 1, 1)) for i in range(min(samples, n))})
        diffs = [i + 1 - int(lab) for i in idx if (lab := doc[i].get_label() or "").isdigit()]
    finally:
        doc.close()
    if len(diffs) < 3:
        return None
    off, count = Counter(diffs).most_common(1)[0]
    return off if count >= 0.8 * len(diffs) else None


def read_meta(pdf: Path) -> Meta:
    doc = pymupdf.open(pdf)
    md = doc.metadata or {}
    first = "\n".join(doc[i].get_text("text") for i in range(min(2, doc.page_count)))
    arxiv = re.search(r"arXiv:\s*(\d{4}\.\d{4,5})(v\d+)?", first)
    doi = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", first)
    year = ""
    m = re.search(r"(19|20)\d{2}", md.get("creationDate", "") or "")
    if m:
        year = m.group(0)
    title = (md.get("title") or "").strip()
    if not title or title.lower() in {"untitled", "microsoft word"} or title.endswith(".dvi"):
        ch = chapter_info(pdf)
        title = ch[0] if ch else pdf.stem.replace("_", " ")
    pages = doc.page_count
    kind = "paper" if pages <= 80 and (arxiv or doi or pages <= 50) else "book"
    doc.close()
    return Meta(
        title=title,
        authors=(md.get("author") or "").strip(),
        year=year,
        arxiv=arxiv.group(1) if arxiv else "",
        doi=doi.group(1).rstrip(".") if doi else "",
        pages=pages,
        kind=kind,
    )


def convert(pdf: Path, engine: str | None = None, max_pages: int | None = None) -> list[Page]:
    cfg = config.load()["convert"]
    engine = engine or cfg["engine"]
    max_pages = cfg["max_pages"] if max_pages is None else max_pages
    if engine == "marker":
        return _convert_marker(pdf, max_pages)
    if engine == "pymupdf":
        return _convert_pymupdf(pdf, max_pages)
    raise ValueError(f"unknown convert engine: {engine}")


# ---------------------------------------------------------------- marker

def _load_marker():
    global _MARKER
    if _MARKER is None:
        from marker.converters.pdf import PdfConverter  # noqa: F401  (import check)
        from marker.models import create_model_dict
        from marker.output import text_from_rendered

        _MARKER = (create_model_dict(), text_from_rendered)
    return _MARKER


def _convert_marker(pdf: Path, max_pages: int) -> list[Page]:
    from marker.config.parser import ConfigParser
    from marker.converters.pdf import PdfConverter

    models, text_from_rendered = _load_marker()
    opts = {
        "output_format": "markdown",
        "paginate_output": True,
        "disable_image_extraction": True,
        "force_ocr": bool(config.load()["convert"].get("force_ocr", False)),
    }
    if max_pages:
        opts["page_range"] = f"0-{max_pages - 1}"
    parser = ConfigParser(opts)
    converter = PdfConverter(
        config=parser.generate_config_dict(),
        artifact_dict=models,
        processor_list=parser.get_processors(),
        renderer=parser.get_renderer(),
        llm_service=parser.get_llm_service(),
    )
    rendered = converter(str(pdf))
    text, _, _ = text_from_rendered(rendered)
    return split_paginated(text)


def split_paginated(text: str) -> list[Page]:
    """Split marker's paginated markdown ({N}-----) into pages (N is 0-based)."""
    marks = list(_PAGE_SEP.finditer(text))
    if not marks:
        return [Page(1, text.strip())]
    pages: list[Page] = []
    lead = text[: marks[0].start()].strip()
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end].strip()
        if i == 0 and lead:
            body = lead + "\n\n" + body
        pages.append(Page(int(m.group(1)) + 1, body))
    return pages


# ---------------------------------------------------------------- pymupdf

def _convert_pymupdf(pdf: Path, max_pages: int) -> list[Page]:
    doc = pymupdf.open(pdf)
    n = doc.page_count if not max_pages else min(max_pages, doc.page_count)
    sizes: Counter = Counter()
    raw = []
    for i in range(n):
        d = doc[i].get_text("dict")
        lines = []
        for block in d["blocks"]:
            for line in block.get("lines", []):
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                txt = "".join(s["text"] for s in spans).strip()
                size = max(s["size"] for s in spans)
                bold = all("Bold" in s["font"] or (s["flags"] & 16) for s in spans)
                lines.append((txt, size, bold))
                sizes[round(size, 1)] += len(txt)
        raw.append(lines)
    doc.close()
    body = sizes.most_common(1)[0][0] if sizes else 10.0
    numbered = re.compile(r"^(\d+(\.\d+)*)\.?\s+[A-Z]")
    pages = []
    for i, lines in enumerate(raw):
        out = []
        for txt, size, bold in lines:
            short = len(txt) < 120
            if short and size >= body * 1.35:
                out.append("# " + txt)
            elif short and (size >= body * 1.12 or (bold and numbered.match(txt))):
                depth = numbered.match(txt).group(1).count(".") + 2 if numbered.match(txt) else 2
                out.append("#" * min(depth, 6) + " " + txt)
            else:
                out.append(txt)
        pages.append(Page(i + 1, "\n".join(out)))
    return pages
