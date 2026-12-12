"""The fast converter: Markdown from a PDF's own text layer, with no AI model.

PyMuPDF gives every line of text with its position and fonts. This module works out from them what a reader
sees: which lines are headings, which are running heads and page numbers, where paragraphs and program
listings begin, and what is raised, lowered or above a fraction bar: x^2, N_hits, e^(−βE), (a + b)/2. Formulas
stay plain text, in the order the PDF stores their parts, and a symbol whose font does not say what it is
becomes □. A scanned PDF has only the text its OCR left in it.

The Markdown has # headings, ``` around listings, two spaces at the end of a line that is meant to end there,
and a backslash before #, _ and ^ that are in the text itself (not in listings).

No rule here knows a book or a publisher: each compares a line with the rest of the same document."""
from __future__ import annotations

import re
import threading
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median

import pymupdf

VERSION = 1  # raise it when the output changes: converted text is kept, and this is part of its file name
FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
# For everything that opens a PDF: PyMuPDF is not made for several threads, and the server draws pages (see pages.py) while
# it reads new PDFs.
LOCK = threading.Lock()

# ---- characters
BOLD = re.compile(r"bold|black|heavy|demi|semibd|medi|cmbx|cmssbx|bx\d|\.b$|-b$|bd(?:$|[-,])", re.I)
MONO = re.compile(r"mono|courier|consol|typewriter|cmtt|\btt\d|menlo|inconsolata", re.I)
MATHS = re.compile(r"cm(?:mi|sy|ex|bsy|mib)|msam|msbm|symbol|math|mtmi|mtsy|mtex|rsfs|eufm|^Adv(?:P|TT)", re.I)
LIGATURES = {0xFB00: "ff", 0xFB01: "fi", 0xFB02: "fl", 0xFB03: "ffi", 0xFB04: "ffl", 0xFB05: "st", 0xFB06: "st",
             0xAD: None, 0x200B: None, 0xFEFF: None, 0xA0: " ", 0x2002: " ", 0x2003: " ", 0x2009: " ", 0x200A: " "}
ACCENTS = {"¨": "̈", "´": "́", "ˆ": "̂", "˜": "̃", "ˇ": "̌", "˝": "̋", "˚": "̊"}
ACCENT = re.compile(f"([{''.join(ACCENTS)}]) ?([A-Za-zı])")
# Two kinds of maths font whose PDFs give character codes instead of symbols. TeX's font for large symbols has no
# letters, so an X from it is a sum sign. A typesetter's fonts (names that begin with Adv or TeXCM) give ¼ for =.
TEX_LARGE = re.compile(r"cmex|TeXCMMathsExt", re.I)
LARGE = dict(zip("PXQYRZpqrs", "∑∑∏∏∫∫√√√√")) | {chr(a): b for a, b in zip(
    (0, 1, 2, 3, 8, 9, 10, 11, 12, 13, 16, 17, 18, 19, 20, 21, 26, 27), "()[]{}⟨⟩|‖()()[]{}")}
ADV = re.compile(r"^(?:Adv(?:P|TT|OT)?[0-9a-f]{4}|TeXCMMaths)", re.I)
ADV_SIGNS = {"¼": "=", "þ": "+", "ð": "(", "Þ": ")"}

# ---- lines
TITLE = r"(?=[A-Z0-9À-Þ‘“\"'(–—$]|[a-z][A-Z-])"  # a title starts with a capital, or like "t-J"
DOTTED = re.compile(r"^((?:\d{1,2}|[A-Z])(?:\.\d{1,2}){1,4})\.?\s+" + TITLE)  # 2.1  2.1.3.  A.1
SINGLE = re.compile(r"^(\d{1,2})\.?\s+" + TITLE)  # 3 Methods  3. Methods
ROMAN = re.compile(r"^([IVX]{1,5})\.\s+" + TITLE)  # II. MODEL
LETTER = re.compile(r"^([A-Z])\.\s+" + TITLE)  # A. Lattice, inside roman sections
CHAPTER = re.compile(r"^chapter\s+(\d{1,2})\s*[.:]?\s*", re.I)
PART = re.compile(r"^(?:appendix|part)\s+(?:\d{1,2}|[A-Z]|[IVX]{1,5})\b[.:]?", re.I)
NAMES = re.compile(r"^(abstract|summary|introduction|preface|contents|background|methods?|results?|discussion|conclusions?|"
                   r"acknowledge?ments?|references|bibliography|exercises|problems|notes|further reading|index|appendix)\.?$", re.I)
CAPTION = re.compile(r"^(?:fig|figure|table|eqn?|algorithm|listing)s?\b", re.I)
PAGE_NUMBER = re.compile(r"^[-–—\[(]?\s*(\d{1,4}|[ivxlc]{1,7})\s*[-–—\])]?$")
LEADERS = re.compile(r"(?:\.\s?){4,}\s*\w{1,5}$")  # "2.1 Sampling . . . . . 45"
SPACED = re.compile(r"^(?:\S ){5,}\S?$")  # letters set apart: I N T R O D U C T I O N
RULE = re.compile(r"^[\s‒-―\\_=~-]+$|^[\s□]+$")  # a line of dashes, or of symbols that cannot be read
EQUATION_NUMBER = re.compile(r"(?:^|\s)\((?:[A-Z]\.?)?\d+(?:\.\d+)*[a-z]?\)$")  # (2.14)  (3)  (A.1)
BULLET = re.compile(r"^[•◦▪‣∙●○■]\s")
STEP = re.compile(r"^(?:\d{1,3}[:.]?\s+)?(?:procedure|function|algorithm|input|output|require|ensure|for|while|repeat|until|"
                  r"if|then|else|elif|elsif|end|endif|endfor|do|return|begin|call|print|def|import|from|class)\b", re.I)
SETS = re.compile(r"\s(?:←|:=|<-)\s?")  # a step that sets a variable


@dataclass
class Row:
    """One printed line of one column."""
    text: str
    cells: list[str]  # its parts, where there are wide gaps: a contents line has number, title, page
    x0: float
    x1: float
    y0: float
    y1: float
    base: float  # baseline
    size: float  # of most of it, like the font
    font: str
    bold: bool
    lead: str  # its bold beginning, when the rest is not bold
    block: int

    def beside(self, other: Row) -> bool:
        """Whether this follows the other on the same line, like the rest of a formula after a fraction. The parts of
        a fraction sit two thirds of a line above and below the line they belong to."""
        return self.x0 > other.x0 and abs(self.base - other.base) < 0.9 * max(self.size, other.size)


def _is_bold(s: dict) -> bool:
    return bool(s["flags"] & 16 or BOLD.search(s["font"]))


def _clean(s: dict) -> str:
    """A span's text with plain letters for ligatures and styled maths letters, and □ for unreadable symbols."""
    font, text = s["font"].split("+")[-1], s["text"].translate(LIGATURES)
    if TEX_LARGE.search(font):
        text = "".join(LARGE.get(ch, ch) for ch in text)
    elif ADV.search(font):
        text = "".join(ADV_SIGNS.get(ch, ch) for ch in text)
    out = []
    for ch in text:
        n = ord(ch)
        if 0x1D400 <= n <= 0x1D7FF:
            out.append(unicodedata.normalize("NFKC", ch))
        elif 0xE000 <= n <= 0xF8FF or 0x239B <= n <= 0x23AE:  # pieces of large brackets
            out.append(" ")
        elif n < 32 or 0x7F <= n < 0xA0 or n == 0xFFFD:
            out.append("□" if out[-1:] != ["□"] else "")
        elif ch in "_^":  # really there: below, these two mark lowered and raised text
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _accents(text: str) -> str:
    """Accents on their letters: TeX's older fonts print "H¨older"."""
    return ACCENT.sub(lambda m: unicodedata.normalize("NFC", m[2] + ACCENTS[m[1]]), text)


def _script(text: str, mark: str, before: str) -> str:
    """Raised or lowered text with its mark: x^2, e^(−βE), N_hits."""
    t = text.strip()
    if not t or not before.strip() or re.fullmatch(r"['′″‴]+", t) or (re.fullmatch(r"st|nd|rd|th", t) and before[-1:].isdigit()):
        return text
    return mark + (t if re.fullmatch(r"\w+|[∗*†‡+−-]", t) else f"({t})") + (" " if text[-1:].isspace() else "")


def _main(spans: list[dict]) -> tuple[float, float]:
    """(size, baseline) of a line's main text, not of its indices: the largest size that 30% of it has."""
    sizes: Counter = Counter()
    for s in spans:
        sizes[round(s["size"], 1)] += len(s["text"].strip())
    total, seen, size = sum(sizes.values()), 0, 0.0
    for size in sorted(sizes, reverse=True):
        seen += sizes[size]
        if seen >= 0.3 * total:
            break
    bases: Counter = Counter()
    for s in spans:
        if abs(s["size"] - size) < 0.5:
            bases[round(s["origin"][1], 1)] += len(s["text"].strip())
    return size, (bases.most_common(1)[0][0] if bases else spans[0]["origin"][1])


def _line_text(spans: list[dict], size: float, base: float) -> str:
    out, mark, held, last = "", "", "", size
    for s in spans:
        text = _clean(s)
        if not text.strip():
            if mark:
                held += text
            else:
                out += text
            continue
        rise = base - s["origin"][1]
        small = s["size"] < 0.86 * max(size, last)
        now = "^" if small and rise > 0.15 * size else "_" if small and rise < -0.06 * size else ""
        if now != mark and held:
            out += _script(held, mark, out)
            held = ""
        mark = now
        if mark:
            held += text
        else:
            if re.search(r"[\^_]\w+$", out) and text[0].isalnum():
                out += " "  # x^λ c, not x^λc
            out += text
            last = s["size"]
    return out + (_script(held, mark, out) if held else "")


def _left(line: dict) -> float:
    """Where the first letter of a line is. Its box can begin further left, with spaces: in some PDFs they indent a listing."""
    for s in line["spans"]:
        spaces = len(s["text"]) - len(s["text"].lstrip())
        if spaces < len(s["text"]):
            x0, _, x1, _ = s["bbox"]
            return x0 + spaces * ((x1 - x0) / len(s["text"]) if MONO.search(s["font"]) else 0.25 * s["size"])
    return line["bbox"][0]


def _unspace(page, boxes: set[tuple]) -> dict[tuple, str]:
    """The words of lines whose letters are set apart: the gaps between words are wider than those between letters."""
    found = {}
    for block in page.get_text("rawdict", flags=FLAGS)["blocks"]:
        for line in block.get("lines", []):
            if tuple(line["bbox"]) not in boxes:
                continue
            solid = [c for s in line["spans"] for c in s["chars"] if c["c"].strip()]
            gaps = [b["bbox"][0] - a["bbox"][2] for a, b in zip(solid, solid[1:])]
            usual = sorted(gaps)[len(gaps) // 3] if gaps else 0  # most gaps are between letters
            wide = max(2 * usual, usual + 0.2 * line["spans"][0]["size"])
            found[tuple(line["bbox"])] = solid[0]["c"] + "".join((" " if g > wide else "") + c["c"] for g, c in zip(gaps, solid[1:]))
    return found


def _rows(page) -> list[Row]:
    lines = [(i, l) for i, b in enumerate(page.get_text("dict", flags=FLAGS)["blocks"]) for l in b.get("lines", [])
             if any(s["text"].strip() for s in l["spans"])]
    level = [(i, l) for i, l in lines if abs(l["dir"][1]) < 0.1]
    if len(level) > 0.3 * len(lines):  # drop text printed sideways in the margin, but keep a page that is turned
        lines = level
    spaced = {tuple(l["bbox"]) for _, l in lines if SPACED.match("".join(s["text"] for s in l["spans"]).strip())}
    words = _unspace(page, spaced) if spaced else {}

    printed: list[tuple[int, float, float, list[dict]]] = []  # (block, size, baseline, the pieces of one printed line)
    for i, line in lines:
        size, base = line["main"] = _main(line["spans"])
        if printed:
            j, s, b, pieces = printed[-1]
            if i == j and abs(b - base) < 0.3 * max(s, size) and line["bbox"][0] > pieces[-1]["bbox"][2] - 2:
                pieces.append(line)
                continue
        printed.append((i, size, base, [line]))

    rows = []
    for i, size, base, pieces in printed:
        cells: list[str] = []
        end = None
        for line in pieces:
            x0, _, x1, _ = line["bbox"]
            text = words.get(tuple(line["bbox"])) or _line_text(line["spans"], *line["main"])
            text = re.sub(r"\s+", " ", _accents(text)).strip()
            if cells and x0 - end < 1.5 * size:
                cells[-1] = f"{cells[-1]} {text}".strip()
            elif text:
                cells.append(text)
            end = x1
        text = " ".join(cells)
        if not text or size < 1 or RULE.match(text):  # text of no size is hidden text
            continue
        spans = [s for line in pieces for s in line["spans"] if s["text"].strip()]
        if len(pieces) > 1:
            size, base = _main(spans)
        fonts: Counter = Counter()
        bold = 0
        for s in spans:
            n = len(s["text"].strip())
            bold += n * _is_bold(s)
            if abs(s["size"] - size) < 0.5:
                fonts[s["font"].split("+")[-1]] += n
        total = sum(len(s["text"].strip()) for s in spans)
        lead = ""
        if 0 < bold < 0.9 * total and _is_bold(spans[0]):  # "3.3.1. Two examples. Suppose ...": its bold beginning
            first = []
            for s in (s for line in pieces for s in line["spans"]):
                if s["text"].strip() and not _is_bold(s):
                    break
                first.append(_clean(s))
            lead = re.sub(r"\s+", " ", _accents("".join(first))).strip()
            if not text.startswith(lead):  # its pieces were apart: "3.3.1." and "Two examples."
                n = len(re.sub(r"\s", "", lead))
                cut = next((k for k in range(len(text)) if len(re.sub(r"\s", "", text[:k])) == n), 0)
                lead = text[:cut]
        boxes = [line["bbox"] for line in pieces]
        rows.append(Row(text, cells, min(_left(line) for line in pieces), max(b[2] for b in boxes), min(b[1] for b in boxes),
                        max(b[3] for b in boxes), base, size, fonts.most_common(1)[0][0], bold >= 0.9 * total, lead, i))
    return rows


# ---------------------------------------------------------------- the document as a whole

def _is_scan(doc) -> bool:
    """Whether the pages are pictures, with text from OCR behind them."""
    n = doc.page_count
    sample = sorted({round(i * (n - 1) / 9) for i in range(10)})
    full = sum(any(abs(pymupdf.Rect(im["bbox"]) & doc[i].rect) > 0.7 * abs(doc[i].rect) for im in doc[i].get_image_info())
               for i in sample)
    return full > 0.6 * len(sample)


class _Style:
    """What is usual in this document, so that what stands out can be told from it."""

    def __init__(self, pages: list[list[Row]], scan: bool):
        self.scan = scan  # OCR guesses a size for every word, so there the size of a line says little
        rows = [r for page in pages for r in page]
        sizes, fonts, bold, steps, big = Counter(), Counter(), Counter(), Counter(), Counter()
        for r in rows:
            n = len(r.text)
            sizes[round(r.size * 2) / 2] += n
            fonts[r.font] += n
            bold[r.bold] += n
        self.body = sizes.most_common(1)[0][0] if sizes else 10.0
        self.font = fonts.most_common(1)[0][0] if fonts else ""
        self.all_bold = bold[True] > bold[False]
        self.mono = bool(MONO.search(self.font))
        for page in pages:
            for a, b in zip(page, page[1:]):
                if a.block == b.block and abs(a.size - self.body) < 0.6 > abs(b.size - self.body) and 0 < b.base - a.base < 4 * self.body:
                    steps[round((b.base - a.base) * 2) / 2] += 1
        self.pitch = steps.most_common(1)[0][0] if steps else 1.2 * self.body  # from one line to the next
        for r in rows:
            if r.size >= 1.12 * self.body and len(r.text) < 150:
                big[round(r.size)] += 1
        self.levels = {s: i for i, s in enumerate(sorted(big, reverse=True))}
        # sections numbered I, II, ...: both must be there, in order ("V. SMITH" is only a name)
        roman = [m[1] for r in rows if len(r.text) < 120 and (m := ROMAN.match(r.text))]
        self.roman = "I" in roman and "II" in roman[roman.index("I"):]
        # the document's words, to undo hyphenation
        self.words, self.hyphened = Counter(), Counter()
        for r in rows:
            inner = r.text.lower().split()[:-1]
            self.words.update(re.findall(r"[^\W\d_]+", " ".join(w for w in inner if "-" not in w)))
            self.hyphened.update(w.strip(".,;:()") for w in inner if "-" in w)

    def level(self, r: Row) -> int:
        return min(1 + self.levels.get(round(r.size), len(self.levels)), 6)

    def is_mono(self, r: Row) -> bool:
        return not self.mono and bool(MONO.search(r.font))

    def join(self, a: str, b: str) -> str:
        """Line b after line a of the same paragraph: "station-" and "ary" make "stationary", but "spin-" and "flip"
        keep their hyphen if the document writes "spin-flip" elsewhere."""
        m, w = re.search(r"([^\W\d_]+)-$", a), re.match(r"[^\W\d_]+", b)
        if not (m and w):
            return f"{a}\n{b}"
        one, two = (m[1] + w[0]).lower(), f"{m[1]}-{w[0]}".lower()
        if self.words[one] > self.hyphened[two] or (not self.hyphened[two] and w[0][0].islower()):
            return a[:-1] + b
        return a + b


def _edge(rows: list[Row], bottom: bool) -> list[Row]:
    """The rows of a page's first (or last) printed line."""
    if not rows:
        return []
    edge = max(r.base for r in rows) if bottom else min(r.base for r in rows)
    return [r for r in rows if abs(r.base - edge) < 0.4 * r.size]


def _drop_running_heads(pages: list[list[Row]], heights: list[float], st: _Style) -> None:
    """Remove running heads and feet, in place. The first or last line of a page is one if its words come back on
    other pages, if it holds the page's number (which goes up by one a page), or if it stands apart where those do."""
    for bottom in (False, True):
        for _ in range(4):  # there can be several, such as a licence note under the page number
            lines = [_edge(rows, bottom) for rows in pages]
            for i, line in enumerate(lines):  # only near the edge of the page
                if line and (line[0].y0 < 0.75 * heights[i] if bottom else line[0].y1 > 0.2 * heights[i]):
                    lines[i] = []
            cells = [[c for r in line for c in r.cells] for line in lines]
            keys = [" ".join(c).lower() for c in cells]  # with its numbers: "Exercise 3" and "Exercise 4" are headings
            same = Counter(k for k in keys if k)
            words = [re.sub(r"\d+", "", k) for k in keys]
            alike = Counter(words)
            offsets: Counter = Counter()  # printed number minus page index
            held = []
            for i, line in enumerate(lines):
                found = set()
                for r in line:  # at either end: "45 Smith and Jones", "3 of 20"
                    found |= {int(m[1]) - i for m in (re.match(r"\D{0,2}(\d{1,4})(?!\S)", r.cells[0]),
                                                      re.search(r"(?<!\S)(\d{1,4})\D{0,2}$", r.cells[-1]),
                                                      re.search(r"(\d{1,4})\s?(?:/|of)\s?\d{1,4}$", r.cells[-1])) if m}
                held.append(found)
                offsets.update(found)
            enough = max(2, min(3, len(pages) // 3), 0.1 * len(pages))
            good = {d for d, n in offsets.items() if n >= enough}
            # "3 Results" at the top of page 3 is no running head: it stands out, and its words come only once
            title = [not st.scan and any(r.bold or r.size >= 1.12 * st.body for r in line) and alike[w] == 1
                     and bool(m := SINGLE.match(line[0].text)) and _title_like(line[0].text[m.end():], strict=True)
                     for line, w in zip(lines, words)]
            heads = [bool(line) and (same[k] > 2 or (bool(h & good) and not t) or all(PAGE_NUMBER.match(x) for x in c))
                     for line, k, h, c, t in zip(lines, keys, held, cells, title)]
            if not any(heads):
                break
            place = median(line[0].base for line, yes in zip(lines, heads) if yes)
            usual = sum(heads) >= max(3, 0.3 * sum(1 for line in lines if line))
            for i, line in enumerate(lines):
                if line and not heads[i] and usual and abs(line[0].base - place) < (8 if st.scan else 2.5):
                    others = [r.base for r in pages[i] if not any(r is x for x in line)]
                    gap = min((abs(b - line[0].base) for b in others), default=99)
                    heads[i] = gap > 1.3 * st.pitch and (st.scan or max(r.size for r in line) <= 1.1 * st.body)
                if heads[i]:
                    pages[i] = [r for r in pages[i] if not any(r is x for x in line)]


# ---------------------------------------------------------------- one page

def _title_like(t: str, strict: bool = False) -> bool:
    letters = sum(ch.isalpha() for ch in t)
    words = sum(len(w) for w in re.findall(r"[^\W\d_]{3,}", t))
    if words < (4 if strict else 3) or words < 0.5 * letters or letters < 0.5 * len(t.replace(" ", "")) or t[-1] in ",;=":
        return False
    return not strict or ("=" not in t and "□" not in t and bool(re.match(r"[\w\"'‘“(]", t)))


def _heading(rows: list[Row], i: int, st: _Style, chapter: str) -> tuple[int, str, int, str] | None:
    """(level, title, rows used, text after a run-in title) if a heading starts at row i. `chapter` is the chapter of
    the next numbered section, to recognise a chapter's number printed above or after its title."""
    r = rows[i]
    big = r.size >= 1.12 * st.body and not st.scan
    if len(r.text) > 160 or st.is_mono(r) or LEADERS.search(r.text) or CAPTION.match(r.text) or (
            not st.scan and r.size < 0.93 * st.body):
        return None
    if len(r.cells) > 1 and PAGE_NUMBER.match(r.cells[-1]) and not (big and r.cells[-1] == chapter):
        return None  # a line of the contents
    bold = r.bold and not st.all_bold
    if r.lead and not st.all_bold and not big:  # a title that runs into its paragraph: "3.3.1. Two examples. Suppose"
        m = DOTTED.match(r.lead)
        if m and _title_like(r.lead[m.end():]) and r.lead[-1] in ".:?!":
            return m[1].count(".") + 1, r.lead, 1, r.text[len(r.lead):].strip()

    def whole(i: int) -> tuple[str, int]:
        """The title with its further lines: the next rows in the same type, down to a wider gap."""
        r, title, n = rows[i], rows[i].text, 1
        while i + n < len(rows) and n < 7:
            q, p = rows[i + n], rows[i + n - 1]
            if (q.font != r.font or abs(q.size - r.size) > 0.3 or q.bold != r.bold or not 0 < q.base - p.base < 1.7 * r.size
                    or DOTTED.match(q.text) or CHAPTER.match(q.text) or (q.block != p.block and r.size < 1.12 * st.body)):
                break
            title = st.join(title, q.text).replace("\n", " ")
            n += 1
        return title, n

    title, n = whole(i)
    if n > 5 or len(title) > 220:
        return None  # a paragraph in bold
    after = rows[i + n] if i + n < len(rows) else None
    alone = (i == 0 or rows[i - 1].block != r.block) and (
        after is None or after.block != r.block or after.base - rows[i + n - 1].base > 1.3 * st.pitch)
    other = r.font != st.font and not MATHS.search(r.font) and not st.scan
    caps = r.text.upper() == r.text and sum(ch.isalpha() for ch in r.text) > 3

    m = CHAPTER.match(title)
    if m and alone and (big or bold or caps or other) and len(title) < 160:
        title = title[m.end():]
        if not title and after and after.size >= 1.12 * st.body and _title_like(after.text, strict=True):
            title, more = whole(i + n)  # "CHAPTER 5", and its title below
            n += more
        return 1, f"{m[1]} {title}" if title else f"Chapter {m[1]}", n, ""
    if big and re.fullmatch(r"\d{1,2}", title) and after and after.size >= 1.12 * st.body and (
            title == chapter or not chapter) and _title_like(after.text, strict=True):
        more_title, more = whole(i + n)  # the number alone, and the title below
        return 1, f"{title} {more_title}", n + more, ""
    m = re.match(r"^(\D.*\S)\s+(\d{1,2})$", title)
    if m and big and m[2] == chapter and _title_like(m[1], strict=True):
        return 1, f"{m[2]} {m[1]}", n, ""  # the number after the title
    m = DOTTED.match(title)
    if m and _title_like(title[m.end():]) and (big or bold or (alone and (other or caps))):
        return m[1].count(".") + 1, title, n, ""
    m = SINGLE.match(title)
    if m and _title_like(title[m.end():]) and (big or (bold and alone)):
        return 1, title, n, ""
    if PART.match(title) and alone and (big or bold or caps or other) and len(title) < 120:
        return 1, title, n, ""
    if st.roman and alone and (big or bold or caps or other):
        m = ROMAN.match(title)
        if m and _title_like(title[m.end():]):
            return 1, title, n, ""
        m = LETTER.match(title)
        if m and _title_like(title[m.end():]):
            return 2, title, n, ""
    if NAMES.match(title) and alone and (big or bold or caps or other):
        return st.level(r), title, n, ""
    if not _title_like(title, strict=True):
        return None
    if r.size >= 1.18 * st.body and not st.scan or (big and bold):
        return st.level(r), title, n, ""
    if alone and len(title) < 80 and title[0].isupper() and title[-1] not in ".:?!" and (
            bold or (st.scan and caps and re.search(r"[^\W\d_]{5}", title))):
        return st.level(r), title, n, ""
    return None


def _right_edges(rows: list[Row]) -> dict[int, float]:
    """Where full lines end, by block: at the block's own right edge if several of its lines end there, otherwise at
    that of the text above or below in the same column."""
    by_block = defaultdict(list)
    for r in rows:
        by_block[r.block].append(r)
    spans = {b: (min(r.x0 for r in rs), max(r.x1 for r in rs)) for b, rs in by_block.items()}
    own = {b for b, rs in by_block.items()
           if len(rs) > 2 and sum(spans[b][1] - r.x1 < 0.6 * r.size for r in rs) >= max(2, 0.4 * len(rs))}
    out = {}
    for b, (left, right) in spans.items():
        over = [c for c, (x0, x1) in spans.items() if x0 <= (left + right) / 2 <= x1]
        out[b] = right if b in own else max(right, max((spans[c][1] for c in over if c in own), default=0)
                                            or max(spans[c][1] for c in over))
    return out


def _listings(rows: list[Row], edges: dict[int, float], st: _Style) -> dict[int, int]:
    """Program listings, as {first row: row after the last}: typewriter type, or short lines several of which begin a
    step ("for", "if", "end") or set a variable ("x ← 1")."""
    found, i = {}, 0
    short = [edges[r.block] - r.x1 > 3 * r.size or st.is_mono(r) for r in rows]
    step = [bool(STEP.match(r.text)) for r in rows]
    while i < len(rows):
        if not (short[i] and (step[i] or st.is_mono(rows[i]))):
            i += 1
            continue
        j = i + 1
        while j < len(rows) and short[j] and not CAPTION.match(rows[j].text) and rows[j].base - rows[j - 1].base < 1.9 * st.pitch and (
                rows[j].base > rows[j - 1].base - 0.5 * st.pitch):
            j += 1
        run = rows[i:j]
        mono = sum(st.is_mono(r) for r in run)
        steps = sum(step[i:j])
        sets = sum(bool(SETS.search(r.text)) for r in run)
        if (len(run) > 1 and mono > 0.8 * len(run)) or (len(run) > 2 and steps and steps + sets >= max(3, 0.4 * len(run))):
            found[i] = j
            i = j
        else:
            i += 1
    return found


def _formula(r: Row) -> bool:
    """Whether a row is a displayed formula or a part of one: few words, and nothing in columns."""
    if len(r.text) > 90 or len([c for c in r.cells if not EQUATION_NUMBER.fullmatch(c)]) > 1:
        return False
    return sum(len(w) for w in re.findall(r"[^\W\d_]{3,}", r.text)) < 0.45 * len(r.text.replace(" ", ""))


def _fraction(a: Row, b: Row) -> bool:
    """Whether b is the denominator under a: centred on it, and a little further down than the next line of text."""
    return (1.25 * a.size < b.base - a.base < 1.8 * a.size and abs(a.x0 + a.x1 - b.x0 - b.x1) < 0.4 * a.size
            and _formula(a) and _formula(b) and not re.search(r"[=<>≤≥]", a.text + b.text))


def _page_text(rows: list[Row], st: _Style, chapter: str) -> str:
    edges = _right_edges(rows)
    listings = _listings(rows, edges, st) if not st.scan else {}
    contents = sum(bool(LEADERS.search(r.text) or (len(r.cells) > 1 and PAGE_NUMBER.match(r.cells[-1]))) for r in rows) > 5
    out: list[str] = []  # lines; "" between paragraphs
    prev: Row | None = None
    top = bottom = right = 0.0  # of the printed line that out[-1] holds, with its fractions and limits
    i = 0
    while i < len(rows):
        r = rows[i]
        if i in listings:
            block = rows[i:listings[i]]
            left = min(x.x0 for x in block)
            letters = [(x.x1 - x.x0) / len(x.text) for x in block if MONO.search(x.font)]  # all equally wide
            unit = median(letters) if letters else 0.5 * block[0].size
            lines: list[str] = []
            for a, b in zip([None, *block], block):
                if a and b.beside(a):
                    lines[-1] += " " + b.text
                else:
                    lines.append(" " * round((b.x0 - left) / unit) + b.text)
            out += ["", "```", *(re.sub(r"\\([_^])", r"\1", line) for line in lines), "```", ""]
            i, prev = listings[i], None
            continue
        h = _heading(rows, i, st, chapter) if not contents or NAMES.match(r.text) or r.size > 1.3 * st.body else None
        if h:
            level, title, n, rest = h
            out += ["", "#" * min(level, 6) + " " + title, "", *([rest] if rest else [])]
            prev = rows[i + n - 1] if rest else None
            i += n
            continue
        text = "\\" + r.text if r.text.startswith("#") else r.text
        new = False  # whether r begins another printed line
        near = (min(bottom, r.y1) - max(top, r.y0)) / r.size  # how far r overlaps the line in height; below 0, the gap
        if prev is None or not out or not out[-1]:
            out.append(text)
            new = True
        elif _fraction(prev, r) and out[-1].endswith(prev.text):
            parts = [t if re.fullmatch(r"[^\s+−/=,()-]+(?:\([^()]*\))?", t) else f"({t})" for t in (prev.text, r.text)]
            out[-1] = out[-1][:-len(prev.text)] + "/".join(parts)
        elif (r.x0 > right - 0.3 * r.size and near > (-0.5 if _formula(r) else 0.2)) or (
                _formula(prev) and _formula(r) and near > (-0.5 if r.size < 0.86 * st.body else 0.2)):
            out[-1] += " " + text  # what follows a fraction, a limit under a sum, a formula's number
        else:
            new = True
            down = r.base - prev.base
            width = (r.x1 - r.x0) / max(len(r.text), 1)
            room = (edges[prev.block] - prev.x1 > (len(r.text.split()[0]) + 1.5) * width + 2  # the next word would have fitted
                    or EQUATION_NUMBER.fullmatch(prev.cells[-1]))
            ended = out[-1][-1:] in ".!?:”\"" or room
            column = down <= 0 or r.x0 > prev.x1 or r.x1 < prev.x0  # the next column, or somewhere else on the page
            if (BULLET.match(text) or (column and ended) or (not column and down > 1.35 * st.pitch * max(r.size / st.body, 0.8))
                  or (not column and ended and r.x0 - prev.x0 > 0.6 * r.size)):
                out += ["", text]
            elif room:
                out[-1] += "  "  # the line was ended on purpose: Markdown's line break
                out.append(text)
            else:
                out[-1:] = st.join(out[-1], text).split("\n")
        top, bottom, right = (r.y0, r.y1, r.x1) if new else (min(top, r.y0), max(bottom, r.y1), max(right, r.x1))
        prev = r
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def document(pdf: Path) -> pymupdf.Document:
    """The opened PDF, or an error that says what is wrong with it."""
    doc = None
    try:
        doc = pymupdf.open(pdf)
    except pymupdf.FileNotFoundError:
        raise
    except Exception:
        pass
    if doc is not None and not doc.is_pdf:  # such as a publisher's sign-in page, saved as paper.pdf
        doc.close()
        doc = None
    if doc is None:  # not raised above: the error would keep the file open, and Windows does not move an open file
        raise RuntimeError("this file is damaged, or it is not a PDF")
    if doc.needs_pass:
        doc.close()
        raise RuntimeError("this PDF is protected with a password: add a copy that opens without one")
    return doc


def read(pdf: Path, max_pages: int = 0) -> list[tuple[int, str]]:
    """[(PDF page number, its text as Markdown)]"""
    pages, heights = [], []
    with LOCK:
        doc = document(pdf)
        n = doc.page_count
    try:
        for i in range(min(max_pages or n, n)):
            with LOCK:  # anew for each page, so that drawing one does not wait for a whole book
                pages.append(_rows(doc[i]))
                heights.append(doc[i].rect.height)
        with LOCK:
            scan = _is_scan(doc)
    finally:
        with LOCK:
            doc.close()
    _drop_running_heads(pages, heights, _Style(pages, scan))
    st = _Style(pages, scan)
    chapters, chapter = [], ""  # the chapter of the first numbered section on each page or after it
    for rows in reversed(pages):
        for r in reversed(rows):
            if (m := DOTTED.match(r.text)) and r.size >= 0.93 * st.body and (r.bold or r.lead or r.size >= 1.12 * st.body):
                chapter = m[1].split(".")[0]
        chapters.append(chapter)
    chapters.reverse()
    return [(i + 1, _page_text(rows, st, chapters[i])) for i, rows in enumerate(pages)]
