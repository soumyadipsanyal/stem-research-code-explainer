"""A small demo library, to try everything before adding books of your own.

demo/notes.md holds short notes on numerical methods, written for this app so they can be shared freely, and
demo/code holds small programs that implement them. 'python -m rlib demo' typesets the notes as a PDF with
numbered sections and equations, an algorithm box and printed page numbers, so citations look as they do
for a real book, and puts it in library/inbox. demo/theory-links.json has saved links from some of the programs
to its pages. demo/retrieval.jsonl and demo/explain.jsonl are test sets for it, e.g.
python -m rlib.evaluate retrieval --file demo/retrieval.jsonl"""
from __future__ import annotations

import html
import io
import re
from pathlib import Path

import pymupdf

from . import config

NOTES = config.ROOT / "demo" / "notes.md"
FILE_NAME = "numerical-methods-demo.pdf"
TITLE = "Numerical methods: demo notes"
CSS = """
body { font-family: sans-serif; font-size: 10pt; line-height: 1.35; }
h2 { font-size: 14pt; margin: 14pt 0 6pt 0; }
h3 { font-size: 12pt; margin: 12pt 0 4pt 0; }
p { margin: 0 0 6pt 0; text-align: justify; }
p.eq { text-align: center; margin: 6pt 0 8pt 0; }
pre { font-family: monospace; font-size: 8.5pt; margin: 4pt 0 4pt 12pt; }
li { margin: 0 0 3pt 0; }
"""


def to_html(md: str) -> str:
    """Just enough Markdown for the notes: ## and ### headings, paragraphs, '> ' lines for displayed
    equations, x_i and x_(n+1) for indices, '- ' lists, ``` blocks, `code` and **bold**."""
    out: list[str] = []
    para: list[str] = []
    eq: list[str] = []
    items: list[str] = []
    code: list[str] | None = None

    def inline(s: str) -> str:
        s = html.escape(s, quote=False)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"_(?:\(([^()]+)\)|(\w+))", lambda m: f"<sub>{m[1] or m[2]}</sub>", s)
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)

    def close() -> None:
        if para:
            out.append("<p>" + " ".join(para) + "</p>")
            para.clear()
        if eq:
            out.append('<p class="eq">' + "<br/>".join(eq) + "</p>")
            eq.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>")
            items.clear()

    for line in md.splitlines():
        if code is not None:
            if line.startswith("```"):
                out.append("<pre>" + html.escape("\n".join(code), quote=False) + "</pre>")
                code = None
            else:
                code.append(line)
            continue
        heading = re.match(r"(#{1,3})\s+(.*)", line)
        if line.startswith("```"):
            close()
            code = []
        elif heading:
            close()
            n = len(heading.group(1))
            out.append(f"<h{n}>{inline(heading.group(2))}</h{n}>")
        elif line.startswith("> "):
            if para or items:
                close()
            eq.append(inline(line[2:].strip()))
        elif line.startswith("- "):
            if para or eq:
                close()
            items.append(inline(line[2:].strip()))
        elif not line.strip():
            close()
        elif items and line.startswith("  "):
            items[-1] += " " + inline(line.strip())
        else:
            if eq or items:
                close()
            para.append(inline(line.strip()))
    close()
    return "\n".join(out)


def build(folder: Path | None = None) -> Path:
    """Typeset demo/notes.md as a PDF in `folder` (default: the library inbox). Returns the PDF's path."""
    folder = Path(folder) if folder else config.paths()["inbox"]
    body = to_html(NOTES.read_text(encoding="utf-8"))
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    story = pymupdf.Story(html=f"<body>{body}</body>", user_css=CSS)
    page = pymupdf.paper_rect("a5")
    frame = page + (45, 45, -45, -50)
    more = True
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(frame)
        story.draw(device)
        writer.end_page()
    writer.close()

    doc = pymupdf.open("pdf", buf.getvalue())
    cover = doc.new_page(0, width=page.width, height=page.height)
    cover.insert_textbox(pymupdf.Rect(40, 170, page.width - 40, 260), TITLE, fontsize=20, fontname="helv",
                         align=pymupdf.TEXT_ALIGN_CENTER)
    cover.insert_textbox(pymupdf.Rect(40, 270, page.width - 40, 340),
                         "Sample notes for trying Research Library. Free to use and share.",
                         fontsize=10, fontname="helv", align=pymupdf.TEXT_ALIGN_CENTER)
    # The title page is numbered i and the notes 1, 2, ..., as in a book. From these page labels the app
    # works out that printed page = PDF page - 1, and cites "p. 3" rather than "PDF p. 4".
    doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
                         {"startpage": 1, "prefix": "", "style": "D", "firstpagenum": 1}])
    doc.set_metadata({"title": TITLE, "author": "", "subject": "Demo library for Research Library",
                      "creator": "python -m rlib demo", "producer": "PyMuPDF",
                      "creationDate": "D:20260101000000", "modDate": "D:20260101000000"})
    dest = folder / FILE_NAME
    doc.save(dest, garbage=3, deflate=True)
    doc.close()
    return dest
