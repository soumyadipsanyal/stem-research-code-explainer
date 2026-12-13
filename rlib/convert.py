"""PDF to page-tagged markdown.

Two engines ([convert] engine):
  marker  - layout model + OCR on the GPU; equations come out as LaTeX ($...$, $$...$$).
  pymupdf - the PDF's own text with its headings, listings and indices (see textlayer), no AI model. Any computer,
            seconds for a book. Equations stay plain text, and a scanned page has only the text its OCR left.

Both return a list of Page(number, text) where number is the 1-based PDF page.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from . import config, embed, textlayer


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


_MARKER = None  # what _load_marker gives, kept after the first time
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
    with textlayer.LOCK, textlayer.document(pdf) as doc:
        n = doc.page_count
        ch = chapter_info(pdf)
        if ch and ch[1] and ch[2] - ch[1] + 1 == n:
            return 1 - ch[1]
        idx = sorted({round(i * (n - 1) / max(min(samples, n) - 1, 1)) for i in range(min(samples, n))})
        diffs = [i + 1 - int(lab) for i in idx if (lab := doc[i].get_label() or "").isdigit()]
    if len(diffs) < 3:
        return None
    off, count = Counter(diffs).most_common(1)[0]
    return off if count >= 0.8 * len(diffs) else None


def read_meta(pdf: Path) -> Meta:
    with textlayer.LOCK, textlayer.document(pdf) as doc:
        md, pages = doc.metadata or {}, doc.page_count
        first = "\n".join(doc[i].get_text("text") for i in range(min(2, pages)))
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
    kind = "paper" if pages <= 80 and (arxiv or doi or pages <= 50) else "book"
    return Meta(
        title=title,
        authors=(md.get("author") or "").strip(),
        year=year,
        arxiv=arxiv.group(1) if arxiv else "",
        doi=doi.group(1).rstrip(".") if doi else "",
        pages=pages,
        kind=kind,
    )


def engine(wanted: str | None = None) -> str:
    """"marker" or "pymupdf". "auto" takes Marker if it is installed and has a graphics card to run on."""
    wanted = wanted or config.load()["convert"]["engine"]
    if wanted == "auto":
        return "marker" if marker_installed() and embed.on_gpu() else "pymupdf"
    if wanted not in ("marker", "pymupdf"):
        raise config.ConfigError(f'unknown PDF converter "{wanted}": it must be "auto", "marker" or "pymupdf".')
    if wanted == "marker" and not marker_installed():
        raise config.ConfigError('The converter "marker" needs the full version: run setup with "full" (see README.md).')
    return wanted


def marker_installed() -> bool:
    return find_spec("marker") is not None


def convert(pdf: Path, engine_name: str | None = None, max_pages: int | None = None) -> list[Page]:
    max_pages = config.load()["convert"]["max_pages"] if max_pages is None else max_pages
    if engine(engine_name) == "marker":
        return _convert_marker(pdf, max_pages)
    return [Page(n, text) for n, text in textlayer.read(pdf, max_pages)]


# ---------------------------------------------------------------- marker

def _load_marker():
    """The parts of Marker that are needed here, and its models."""
    global _MARKER
    if _MARKER is None:
        with embed.LOADING:  # not while the search models load
            from marker.config.parser import ConfigParser
            from marker.converters.pdf import PdfConverter
            from marker.models import create_model_dict
            from marker.output import text_from_rendered

            _MARKER = (ConfigParser, PdfConverter, text_from_rendered, create_model_dict())
    return _MARKER


def _convert_marker(pdf: Path, max_pages: int) -> list[Page]:
    ConfigParser, PdfConverter, text_from_rendered, models = _load_marker()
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
