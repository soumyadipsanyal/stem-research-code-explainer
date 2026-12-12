"""The fast PDF reader, on small PDFs made here that are laid out like books and papers."""
import support  # noqa: F401  (first: it sets up the test settings)

import random
import unittest

import pymupdf

from rlib import textlayer
from rlib.chunk import chunk_pages
from rlib.convert import Page

WORDS = ("a chain of states that each new one before it follows after many steps with the same rule whatever was first "
         "how long this takes depends on size and shape while small systems forget their start in little time").split()
ROMAN, BOLD, ITALIC, MONO = "tiro", "tibo", "tiit", "cour"


def prose(seed, sentences=4):
    """Sentences that are different for every seed: lines that come back on other pages are taken for running heads."""
    pick = random.Random(seed)
    return " ".join(" ".join(pick.choices(WORDS, k=14)).capitalize() + "." for _ in range(sentences))


class Book:
    """Pages 420 x 600 with a running head, text set justified in 10 pt, and whatever a test puts on them."""

    def __init__(self, head="2 Random walks"):
        self.doc, self.head, self.y = pymupdf.open(), head, 0.0

    def page(self, number=None):
        self.p = self.doc.new_page(width=420, height=600)
        if self.head:
            self.p.insert_text((50, 40), self.head, fontsize=9, fontname=ITALIC)
            self.p.insert_text((355, 40), str(number or 16 + len(self.doc)), fontsize=9, fontname=ROMAN)
        self.y = 60.0

    def text(self, text, x0=50, x1=370, font=ROMAN, size=10, justify=True, gap=8):
        box = pymupdf.Rect(x0, self.y, x1, 590)
        left = self.p.insert_textbox(box, text, fontsize=size, fontname=font, lineheight=1.2,
                                     align=pymupdf.TEXT_ALIGN_JUSTIFY if justify else pymupdf.TEXT_ALIGN_LEFT)
        assert left >= 0, "the text does not fit on the page"
        self.y = box.y1 - left + gap

    def full_line(self, text, x0=50, x1=370):
        """A line whose words are spread from edge to edge."""
        words = text.split()
        widths = [pymupdf.get_text_length(w, fontname=ROMAN, fontsize=10) for w in words]
        space = (x1 - x0 - sum(widths)) / (len(words) - 1)
        for word, width in zip(words, widths):
            self.p.insert_text((x0, self.y + 10), word, fontname=ROMAN, fontsize=10)
            x0 += width + space
        self.y += 12

    def line(self, *parts, x=50, gap=12):
        """One line of parts (text, font, size, rise), each after the one before."""
        for text, font, size, rise in parts:
            self.p.insert_text((x, self.y + 10 - rise), text, fontname=font, fontsize=size)
            x += pymupdf.get_text_length(text, fontname=font, fontsize=size)
        self.y += 10 + gap

    def read(self, name):
        path = support.TMP / f"{name}.pdf"
        self.doc.save(path)
        return textlayer.read(path)


class Reader(unittest.TestCase):
    def test_headings_paragraphs_and_running_heads(self):
        book = Book()
        for section in range(1, 6):
            book.page()
            book.text(f"2.{section} Walks on a lattice", font=BOLD, size=12)
            book.text(f"Section {section} begins here. " + prose(section))
            book.text(f"2.{section}.1 A special case", font=BOLD)
            book.text(prose(10 + section, 8))
        pages = book.read("book")
        self.assertEqual([n for n, _ in pages], [1, 2, 3, 4, 5])
        text = pages[2][1]
        self.assertTrue(text.startswith("## 2.3 Walks on a lattice\n\nSection 3 begins here. "), text[:80])
        self.assertIn("\n\n### 2.3.1 A special case\n\n", text)
        self.assertNotIn("Random walks", text)  # the running head
        self.assertNotRegex(text, r"(?m)^\d+$")  # and the page number; the heading below them stays, though only its
        # number changes from page to page
        self.assertEqual(text.count("\n\n"), 3)  # nothing else is taken for a paragraph's end
        self.assertNotIn("  \n", text)
        sections = {c.section: c.page_start for c in chunk_pages([Page(n, t) for n, t in pages])}
        self.assertEqual(sections["2.4"], 4)
        self.assertEqual(sections["2.4.1"], 4)

    def test_a_section_on_each_page(self):
        book = Book(head="")
        for n, title in enumerate(("Introduction", "Model", "Results", "Discussion", "Outlook"), 1):
            book.page()
            book.text(f"{n} {title}", font=BOLD)  # its number is also the page's
            book.text(prose(n, 6))
            book.p.insert_text((200, 580), str(n), fontname=ROMAN, fontsize=9)
        for n, text in book.read("short paper"):
            self.assertRegex(text, rf"\A# {n} [A-Z][a-z]+\n\n")
            self.assertNotRegex(text, r"\n\d$")

    def test_indices_powers_and_fractions(self):
        book = Book()
        for n in range(3):
            book.page()
            book.text(prose(n, 6))
        book.line(("The rate N", ROMAN, 10, 0), ("hits", ROMAN, 7, -2), (" grows as L", ROMAN, 10, 0),
                  ("2", ROMAN, 7, 4), (" in my_file.", ROMAN, 10, 0))
        book.y += 12
        top = book.y
        for text, x, dy in (("P(t) =", 150, 0), ("a + b", 190, -7), ("2n", 196.5, 7), ("+ c.", 220, 0)):
            book.p.insert_text((x, top + 10 + dy), text, fontname=ROMAN, fontsize=10)
        text = book.read("formulas")[-1][1]
        self.assertIn("The rate N_hits grows as L^2 in my\\_file.", text)
        self.assertIn("P(t) = (a + b)/2n + c.", text)

    def test_hyphens_at_line_ends(self):
        book = Book(head="")
        book.page()
        for line in ("A spin-flip changes one site of the lattice. The station-", "ary state is reached when every site and every spin-",
                     "flip was tried. Then the stationary state does not", "depend on the state that the chain was started from at"):
            book.full_line(line)
        book.line(("all.", ROMAN, 10, 0))
        book.text(prose(1, 10))
        text = book.read("hyphens")[0][1].replace("\n", " ")
        self.assertIn("The stationary state is reached", text)  # one word elsewhere in the text
        self.assertIn("every spin-flip was tried", text)  # written with a hyphen elsewhere

    def test_listings(self):
        book = Book()
        for n in range(2):
            book.page()
            book.text(prose(n, 8))
        for line in ("def step(x):", "    if x > 0:", "        x -= 1", "    return x"):
            book.line((line, MONO, 9, 0), x=50, gap=1)
        book.y += 14
        for x, line in ((50, "procedure walk"), (50, "input x"), (50, "for i = 1, . . . , n do"), (70, "x := x + ran(-1, 1)"),
                        (50, "output x")):
            book.line((line, ROMAN, 10, 0), x=x, gap=2)
        book.line(("Algorithm 2.1 walk. One walk of n steps from any point x of the", ROMAN, 9, 0), gap=1)
        book.line(("line. Its steps are as long as chance wants them.", ROMAN, 9, 0))
        book.text("After the walk. " + prose(9))
        pages = book.read("listings")
        text = pages[-1][1]
        self.assertIn("```\ndef step(x):\n    if x > 0:\n        x -= 1\n    return x\n```", text)
        self.assertIn("```\nprocedure walk\ninput x\nfor i = 1, . . . , n do\n    x := x + ran(-1, 1)\noutput x\n```\n\n"
                      "Algorithm 2.1 walk.", text)
        chunks = chunk_pages([Page(n, t) for n, t in pages])
        n = next(i for i, c in enumerate(chunks) if "Algorithm 2.1" in c.heading_path)
        self.assertTrue(chunks[n].text.startswith("```\nprocedure walk"), chunks[n].text[:60])
        self.assertTrue(chunks[n].text.endswith("as chance wants them."), chunks[n].text[-60:])  # its whole caption
        self.assertTrue(chunks[n + 1].text.startswith("After the walk."), chunks[n + 1].text[:60])

    def test_a_paper_in_two_columns_with_roman_sections(self):
        book = Book(head="")
        for n, (a, b) in enumerate((("I. INTRODUCTION", "II. MODEL"), ("A. Lattice", "B. Couplings"), ("III. RESULTS", "IV. SUMMARY"))):
            book.page()
            for x, title in ((40, a), (220, b)):
                book.y = 60.0
                book.text(title, x0=x, x1=x + 160, font=BOLD, justify=False)
                book.text(f"Text under {title}. {prose(title, 6)} The end of {title}.", x0=x, x1=x + 160)
        pages = book.read("paper")
        first = pages[0][1]
        self.assertTrue(first.startswith("# I. INTRODUCTION\n\nText under"), first[:60])
        self.assertLess(first.replace("\n", " ").index("The end of I. INTRODUCTION."), first.index("# II. MODEL"))  # column by column
        self.assertIn("## A. Lattice", pages[1][1])
        self.assertIn("II.B", {c.section for c in chunk_pages([Page(n, t) for n, t in pages])})

    def test_a_title_that_runs_into_its_paragraph(self):
        book = Book()
        for n in range(1, 4):
            book.page()
            book.line((f"2.{n}. Two cases.", BOLD, 10, 0), (" Suppose the chain starts anywhere.", ROMAN, 10, 0), gap=2)
            book.text(prose(n, 6))
        self.assertIn("## 2.2. Two cases.\n\nSuppose the chain starts anywhere.", book.read("runin")[1][1])

    def test_symbols_that_cannot_be_read(self):
        self.assertEqual(textlayer._clean({"font": "AdvP4C4E74", "text": "a ¼ b þ ð1 \x02 xÞ"}), "a = b + (1 □ x)")
        self.assertEqual(textlayer._clean({"font": "CMEX10", "text": "X"}), "∑")
        self.assertEqual(textlayer._clean({"font": "ABCDEF+CMR10", "text": "eﬃcient ﬂuid"}), "efficient fluid")

    def test_scans_have_the_text_of_their_ocr(self):
        doc = pymupdf.open()
        picture = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 42, 60))
        picture.clear_with(200)
        for n in range(3):
            page = doc.new_page(width=420, height=600)
            page.insert_image(page.rect, pixmap=picture)
            page.insert_textbox(pymupdf.Rect(50, 60, 370, 560), f"Page {n} of the scan. {prose(n)}", fontsize=10,
                                fontname=MONO, render_mode=3)
        path = support.TMP / "scan.pdf"
        doc.save(path)
        with pymupdf.open(path) as d:
            self.assertTrue(textlayer._is_scan(d))
        text = textlayer.read(path)[0][1]
        self.assertIn("Page 0 of the scan.", text)
        self.assertNotIn("```", text)  # OCR text often comes in Courier, and is not a program


if __name__ == "__main__":
    unittest.main()
