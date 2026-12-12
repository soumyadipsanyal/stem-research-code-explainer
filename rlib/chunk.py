"""Split page-tagged markdown into section chunks.

A chunk is one section (or part of a long section) with its heading path, its section
number, the PDF pages it spans, and labels found in it (equation numbers, Algorithm 2.1,
Theorem 3.4, ...). Labels make "eq. (2.14)" or "Algorithm 1.1" findable by exact search.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .convert import Page

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
SECNUM = re.compile(
    r"^(?:\*\*)?("
    r"\d+(?:\.\d+)*"          # 4, 4.2, 4.2.1
    r"|[A-Z](?:\.\d+)+"       # A.1, B.2.3 (appendices)
    r"|[IVX]{1,5}(?=\.)"      # I. II. IV.  (papers: roman sections need the dot)
    r"|[A-Z](?=\.)"           # A. B.  (lettered subsections need the dot, so "A Guide to ..." is not one)
    r")\.?(?:\*\*)?\s+\S"
)
ROMAN = re.compile(r"^[IVX]{1,5}$")
CHAPTER = re.compile(r"^chapter\s+(\d+)\.?$", re.I)  # "CHAPTER 4" on a line of its own, as some books print it
# Exercises, references and the like at a chapter's end belong to the chapter, not to its last section.
END_MATTER = re.compile(r"^(exercises|problems|references|notes|bibliography|further reading)$", re.I)
LABEL = re.compile(
    r"\b(Algorithm|Alg\.|Theorem|Lemma|Proposition|Definition|Corollary|Exercise|Example|Table|Figure|Fig\.)\s+"
    r"((?:\d+|[A-Z])(?:\.\d+)+)"
)
LABEL_NAME = {"Figure": "Fig.", "Alg.": "Algorithm"}  # some books write "Alg. 5.7" for Algorithm 5.7
EQ_TAG = re.compile(r"\\tag\{([^}]+)\}|\((\d+\.\d+[a-z]?)\)\s*\$?\$?\s*$", re.M)
# A caption under pseudo-code, as in many textbooks' algorithm boxes: "**Algorithm 1.1** metropolis-step. One ...".
# It closes its algorithm, so each algorithm becomes one chunk named after it.
CAPTION = re.compile(r"^\s*\**\s*Algorithm\s+(\d+\.\d+)\**\s+\**([a-z][\w-]*(?:\([\w-]+\))?)\**\.")


@dataclass
class Chunk:
    heading_path: str
    section: str
    page_start: int
    page_end: int
    text: str
    labels: list[str] = field(default_factory=list)


def _clean_heading(t: str) -> str:
    t = re.sub(r"</?[a-zA-Z][^>]*>", "", t)  # <sup>2</sup>, <span id=...> left by Marker
    t = re.sub(r"[*_`]+", "", t).strip()
    t = re.sub(r"\s+", " ", t)
    # Marker sometimes glues a section number to its title ("5.2.3Cluster algorithms") or puts it last
    # ("Density of states from thermodynamics 5.1.5"): put it first, then a space.
    t = re.sub(r"^(\d+(?:\.\d+)+)(?=[A-Z])", r"\1 ", t)
    return re.sub(r"^(\D.*?)\s+(\d+\.\d+\.\d+)$", r"\2 \1", t)


def _numbering(title: str, stack: list[tuple[int, str, str]], md_level: int) -> tuple[int, str]:
    """(level, section label) for a heading. The section number decides the depth, because Marker's
    markdown levels are unreliable: "2.1.3" is level 3; roman "II." is level 1 and a lettered "A." under it
    is level 2, labelled "II.A". An unnumbered heading inside a numbered section goes one level below it,
    so a boxed algorithm inside 4.2.1 is still cited as 4.2.1. A bare "CHAPTER 4" heading is section 4, so the
    chapter's opening text is not filed under the previous chapter's last section. "Exercises", "References"
    and similar end parts are cited as the chapter (section 5), not as its last section (5.3.2)."""
    ch = CHAPTER.match(title)
    if ch:
        return 1, ch.group(1)
    if END_MATTER.match(title):
        secs = [s for _, _, s in stack if s and s[0].isdigit()]
        if secs:
            return 2, secs[-1].split(".")[0]
    m = SECNUM.match(title)
    sec = m.group(1) if m else ""
    if len(sec) == 1 and sec.isalpha() and not ROMAN.match(sec):
        roman = [s for lv, _, s in stack if lv == 1 and ROMAN.match(s)]
        if roman:
            return 2, f"{roman[-1]}.{sec}"
        sec = ""  # a lone letter outside roman sections is an initial ("J. J. SMITH"), not a section
    if not sec:
        numbered = [lv for lv, _, s in stack if s]
        return (max(md_level, numbered[-1] + 1) if numbered else md_level), ""
    return sec.count(".") + 1, sec


def _labels(text: str) -> list[str]:
    found = []
    for m in LABEL.finditer(text):
        name = LABEL_NAME.get(m.group(1), m.group(1))
        found.append(f"{name} {m.group(2)}")
    for m in EQ_TAG.finditer(text):
        tag = m.group(1) or m.group(2)
        if tag:
            found.append(f"eq. ({tag.strip('()')})")
    seen, out = set(), []
    for x in found:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out[:40]


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    in_math = False
    for para in re.split(r"\n\s*\n", text):
        # never break inside a $$ display block
        can_split = not in_math
        if para.count("$$") % 2 == 1:
            in_math = not in_math
        if cur and len(cur) + len(para) > limit and can_split:
            parts.append(cur.strip())
            cur = ""
        cur += para + "\n\n"
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _algorithm_start(lines: list[str]) -> int:
    """Where the pseudo-code before a caption begins: the last line saying "procedure", moved back to the
    opening line of its $$ or ``` block. 0 if there is none."""
    for i in range(len(lines) - 2, -1, -1):
        if "procedure" in lines[i]:
            for k in range(i, -1, -1):
                s = lines[k].strip()
                if s.startswith(("```", "$$")):
                    return k
                if not s:
                    break
            return i
    return 0


def chunk_pages(pages: list[Page], max_chars: int = 3500, min_chars: int = 250) -> list[Chunk]:
    stack: list[tuple[int, str, str]] = []  # (level, heading, section label or "")
    chunks: list[Chunk] = []
    buf: list[str] = []
    pgs: list[int] = []  # the page of each line in buf

    def current_path() -> str:
        return " > ".join(h for _, h, _ in stack)

    def current_section() -> str:
        for _, _, sec in reversed(stack):
            if sec:
                return sec
        return ""

    def flush(force: bool = False, name: str = "", upto: int | None = None):
        """Make chunks of the buffer, or of its first `upto` lines."""
        nonlocal buf, pgs
        n = len(buf) if upto is None else upto
        lines, line_pages = buf[:n], pgs[:n]
        text = "\n".join(lines).strip()
        if not text:
            buf, pgs = buf[n:], pgs[n:]
            return
        body_only = "\n".join(l for l in lines if not HEADING.match(l)).strip()
        if not force and len(body_only) < min_chars:
            return  # too small: keep accumulating into the next section
        used = [p for p, l in zip(line_pages, lines) if l.strip()]
        path = " > ".join(p for p in (current_path(), name) if p)
        for part in _split_long(text, max_chars):
            chunks.append(Chunk(path, current_section(), used[0], used[-1], part, _labels(part)))
        buf, pgs = buf[n:], pgs[n:]

    closing = ""  # the algorithm whose caption is being read: it can take several lines

    for page in pages:
        for line in page.text.splitlines():
            m = HEADING.match(line)
            if m and _clean_heading(m.group(2)).startswith(("$", "\\")):
                line, m = m.group(2), None  # Marker sometimes marks a display formula as a heading
            cap = CAPTION.match(line) if not m else None
            if closing and (m or cap or not line.strip()):
                flush(force=True, name=closing)
                closing = ""
            if m:
                flush()
                title = _clean_heading(m.group(2))
                if not title:
                    continue
                level, sec = _numbering(title, stack, len(m.group(1)))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, title, sec))
            buf.append(line)
            pgs.append(page.number)
            if cap:
                # In a book the algorithm box usually sits inside a section: the section's text before it
                # stays a chunk of that section, and the algorithm chunk is just the box and its caption.
                start = _algorithm_start(buf)
                prose = "\n".join(l for l in buf[:start] if not HEADING.match(l)).strip()
                if start and len(prose) >= min_chars:
                    flush(force=True, upto=start)
                closing = f"Algorithm {cap.group(1)} {cap.group(2)}"
        if closing:
            flush(force=True, name=closing)
            closing = ""
    flush(force=True)
    return chunks
