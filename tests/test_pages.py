"""The pages themselves: what on them code can be linked to, and finding the page that a saved link means."""
import support  # noqa: F401  (first: it sets up the test settings)

import base64
import json
import unittest
from pathlib import Path
from unittest import mock

import pymupdf
from fastapi.testclient import TestClient

from rlib import config, demo, ingest, pages, server, store


def add(name: str, title: str, texts: list[str], author: str = "") -> dict:
    """A PDF with one text on each page, where lines that begin with a number are headings. Its source in the library."""
    doc = pymupdf.open()
    for text in texts:
        html = "".join(f"<h2>{line}</h2>" if line[0].isdigit() else f"<p>{line}</p>" for line in text.splitlines())
        doc.new_page(width=420, height=595).insert_htmlbox(pymupdf.Rect(40, 40, 380, 560), html)
    doc.set_metadata({"title": title, "author": author})
    doc.save(config.paths()["inbox"] / name)
    doc.close()
    ingest.scan_inbox()
    return next(s for s in store.sources() if Path(s["path"]).name == name)


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store.init()
        if not any(Path(s["path"]).name == demo.FILE_NAME for s in store.sources()):
            demo.build()
            ingest.scan_inbox()
        cls.demo = next(s for s in store.sources() if Path(s["path"]).name == demo.FILE_NAME)

    def setUp(self):
        before = {s["id"] for s in store.sources()}
        self.addCleanup(lambda: [store.remove_source(s["id"]) for s in store.sources() if s["id"] not in before])

    def every_choice(self, source):
        return [c for p in range(1, source["pages"] + 1) for c in pages.of_page(source["id"], p, 300)["choices"]]

    # ---- what is on a page

    def test_items_are_where_they_stand(self):
        for text, items in (
            ("$$E = -J \\sum s_i s_j \\tag{2.14}$$\nEquation (2.14) holds, see also (2.15).", ["eq. (2.14)"]),
            ("x_(k+1) = x_k − f(x_k) (2.3)\nIt follows (2.3) that", ["eq. (2.3)"]),
            ("p = min(1, π(b)/π(a)) (12)\nas was shown in (3)\nand in Ref. (4)", ["eq. (12)"]),
            ("(A.7)\n(1.2a)", ["eq. (A.7)", "eq. (1.2a)"]),
            ("**Algorithm 1.1** metropolis-step.\nAlgorithm 1.1 is used in\nTheorem 2.3 implies that", ["Algorithm 1.1"]),
            ("FIG. 4. The energy.\nFigure 5: Its variance.\nTable II. Results", ["Fig. 4", "Fig. 5", "Table II"]),
            ("Theorem 2.3. Let f be smooth.\n<b>Lemma 2.4</b> Let g be too.", ["Theorem 2.3", "Lemma 2.4"]),
            ("Example code for figures", []),
        ):
            self.assertEqual(pages.items(text), items, text)

    def test_what_a_page_offers(self):
        page = pages.of_page(self.demo["id"], 4, 600)
        self.assertEqual((page["page"], page["pages"], page["cite"], page["marks"], page["sure"]), (4, 5, "Numerical methods, p. 3", [], True))
        cites = [c["cite"] for c in page["choices"]]
        self.assertIn("Numerical methods, §2.1, p. 3", cites)
        simpson = next(c for c in page["choices"] if c["cite"] == "Numerical methods, §2.1, p. 3, eq. (2.2)")
        self.assertEqual(simpson["source"], {"title": demo.TITLE, "year": "2026", "section": "2.1", "heading": "2.1 The trapezoidal and Simpson rules",
                                             "item": "eq. (2.2)", "page": 3, "pdf_page": 4, "pdf_pages": 5})
        picture = pymupdf.Pixmap(base64.b64decode(page["png"]))
        self.assertEqual(picture.width, 600)

    def test_each_item_has_one_mark_around_its_number(self):
        n = 0
        with pymupdf.open(self.demo["path"]) as doc:
            for about in (c["source"] for c in self.every_choice(self.demo) if "item" in c["source"]):
                with self.subTest(about["item"]):
                    marks = pages.of_page(self.demo["id"], about["pdf_page"], 300, about["item"])["marks"]
                    self.assertEqual(len(marks), 1)
                    sheet = doc[about["pdf_page"] - 1]
                    x0, y0, x1, y1 = marks[0]
                    box = pymupdf.Rect(x0 * sheet.rect.width, y0 * sheet.rect.height, x1 * sheet.rect.width, y1 * sheet.rect.height)
                    words = [w[4] for w in sheet.get_text("words") if box.contains(pymupdf.Rect(w[:4]).tl + (2, 2))]
                    self.assertEqual(" ".join(words), about["item"].removeprefix("eq. "))
                    n += 1
        self.assertEqual(n, 10)  # nine equations and an algorithm

    def test_a_passage_over_two_pages(self):
        with store.connect() as con:
            chunk = con.execute("SELECT id, page_start, page_end FROM chunks WHERE source_id=? AND page_end > page_start "
                                "AND section='1.2'", (self.demo["id"],)).fetchone()
        page = pages.of_passage(chunk["id"], 300)
        self.assertEqual(page["page"], chunk["page_start"])
        cites = [c["cite"] for c in page["choices"]]
        self.assertEqual(cites[0], "Numerical methods, §1.2, pp. 1–2")
        self.assertIn("Numerical methods, §1.2, p. 2, eq. (1.2)", cites)  # on the second page

    def test_there_is_no_page_before_the_first_or_after_the_last(self):
        self.assertEqual([pages.of_page(self.demo["id"], n, 300)["page"] for n in (-3, 0, 1, 5, 6, 999)], [1, 1, 1, 5, 5, 5])

    # ---- from a link to its page

    def test_every_link_finds_its_page(self):
        for c in self.every_choice(self.demo):
            page = pages.of_link(c["source"], 300)
            self.assertEqual((page["source"], page["page"], page["sure"]), (self.demo["id"], c["source"]["pdf_page"], True), c["cite"])
            self.assertEqual(bool(page["marks"]), "item" in c["source"])

    def test_the_links_that_come_with_the_demo(self):
        links = json.loads(demo.NOTES.with_name("theory-links.json").read_text(encoding="utf-8"))["links"]
        for link in links:
            page = pages.of_link(link["source"], 300)
            self.assertEqual((page["page"], page["sure"], len(page["marks"])), (link["source"]["pdf_page"], True, 1), link["cite"])
            self.assertIn({"cite": link["cite"], "source": link["source"]}, page["choices"])  # as a new link would be

    def test_in_another_copy_of_the_book(self):
        links = self.every_choice(self.demo)
        with pymupdf.open(self.demo["path"]) as doc:  # a copy with another cover, and the only one here
            doc.new_page(0)
            doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1}, {"startpage": 2, "prefix": "", "style": "D", "firstpagenum": 1}])
            doc.save(config.paths()["inbox"] / "another-copy.pdf")
        ingest.scan_inbox()
        copy = next(s for s in store.sources() if Path(s["path"]).name == "another-copy.pdf")
        with mock.patch.object(store, "sources", return_value=[copy]):
            for c in links:
                if "page" in c["source"]:
                    page = pages.of_link(c["source"], 300)
                    self.assertEqual((page["page"], page["sure"]), (c["source"]["pdf_page"] + 1, False), c["cite"])

    def test_chapters_that_have_the_title_of_the_book(self):
        text = "The energy of all spins is the sum over the bonds between them, and each bond counts once. " * 6
        one = add("chapter-1.pdf", "Spin models", [f"1.1 Two colours\n{text}", f"1.2 Its energy\n{text}"], "Ann Author")
        two = add("chapter-2.pdf", "Spin models", [f"2.1 More colours\n{text}", f"2.2 Their energy\n{text}"], "Ann Author")
        for s in (one, two):
            choices = self.every_choice(s)
            self.assertEqual(len([c for c in choices if c["source"].get("section")]), 2, choices)
            for c in choices:
                page = pages.of_link(c["source"], 300)
                self.assertEqual((page["source"], page["sure"]), (s["id"], True), c["cite"])
        # without a section it could be either, and that is said
        about = {"title": "Spin models", "authors": "Ann Author", "pdf_page": 2, "pdf_pages": 2}
        self.assertEqual((pages.of_link(about, 300)["page"], pages.of_link(about, 300)["sure"]), (2, False))

    def test_a_book_of_the_same_name_by_somebody_else(self):
        add("other.pdf", "Statistical mechanics", ["Entropy is a measure of disorder."], "Ann Author")
        about = {"title": "Statistical mechanics", "authors": "Bob Writer", "pdf_page": 1, "pdf_pages": 1}
        with self.assertRaises(pages.NotThere):
            pages.of_link(about, 300)
        self.assertEqual(pages.of_link({**about, "authors": "A. Author"}, 300)["title"], "Statistical mechanics")

    def test_what_is_not_there_is_said(self):
        with self.assertRaisesRegex(pages.NotThere, r"^Newman, Monte Carlo, 1999 is not in your library \(doi 10\.1/x\)\. Add the PDF"):
            pages.of_link({"title": "Monte Carlo", "authors": "Newman", "year": "1999", "doi": "10.1/x"}, 300)
        with self.assertRaisesRegex(pages.NotThere, "^This book or paper is not in your library"):
            pages.of_link({}, 300)
        gone = add("gone.pdf", "Gone", ["Here today."])
        Path(gone["path"]).unlink()
        with self.assertRaisesRegex(pages.NotThere, "The PDF is not where it was"):
            pages.of_page(gone["id"], 1, 300)

    def test_over_http(self):
        ask = TestClient(server.app).post
        about = self.every_choice(self.demo)[-1]["source"]
        self.assertEqual(ask("/page", json={"link": {**about, "year": 2026, "by": "hand"}}).json()["page"], about["pdf_page"])
        self.assertEqual(ask("/page", json={"source": self.demo["id"], "page": 3, "item": "eq. (1.2)"}).json()["page"], 3)
        by_hand = {"title": demo.TITLE.upper(), "authors": None, "year": 2026, "item": "eq. (2.2)", "page": "3"}
        self.assertEqual(ask("/page", json={"link": by_hand}).json()["page"], 4)
        self.assertEqual(ask("/page", json={"link": {**by_hand, "page": "xii"}}).json()["detail"][0]["loc"][-1], "page")
        self.assertEqual(ask("/page", json={}).status_code, 400)
        answer = ask("/page", json={"id": 10**9})
        self.assertEqual((answer.status_code, answer.json()["detail"]), (404, "This passage is not in the library any more. Search again."))


if __name__ == "__main__":
    unittest.main()
