"""The whole path from a PDF to cited search results, on the demo notes."""
import support  # noqa: F401  (first: it sets up the test settings)

import argparse
import sys
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from rlib import config, demo, evaluate, ingest, search, server, sources, store


def demo_source():
    return next((s for s in store.sources() if Path(s["path"]).name == demo.FILE_NAME), None)


class DemoLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store.init()
        if demo_source() is None:
            demo.build()
            ingest.scan_inbox()
        cls.source = demo_source()
        assert cls.source, "the demo PDF was not ingested"

    def test_demo_pdf(self):
        with pymupdf.open(self.source["path"]) as doc:
            self.assertGreaterEqual(doc.page_count, 4)
            self.assertEqual([doc[0].get_label(), doc[1].get_label(), doc[2].get_label()], ["i", "1", "2"])
            self.assertEqual(doc.metadata["title"], demo.TITLE)
            text = "".join(page.get_text() for page in doc)
        for symbol in "π≈√Δ∝":  # the maths symbols survive typesetting and text extraction
            self.assertIn(symbol, text)

    def test_name_and_printed_pages(self):
        self.assertEqual(self.source["short"], "Numerical methods")
        self.assertEqual(self.source["page_offset"], 1)
        self.assertGreater(self.source["chunks"], 5)

    def test_search_cites_section_and_printed_page(self):
        top = search.search("Metropolis rule detailed balance acceptance probability", k=5)["results"][0]
        self.assertEqual(top["section"], "1.2")
        self.assertRegex(top["citation"], r"^Numerical methods, §1\.2, pp?\. \d")
        self.assertNotIn("PDF p", top["citation"])

    def test_labels_are_searchable(self):
        results = search.search("Algorithm 1.1 metropolis-step", k=3)["results"]
        self.assertIn("Algorithm 1.1", [x.strip() for r in results for x in (r["labels"] or "").split(";")])

    def test_demo_retrieval_straight_from_code(self):
        args = argparse.Namespace(file=str(config.ROOT / "demo" / "retrieval.jsonl"), modes="auto")
        with mock.patch.object(evaluate, "REPORTS", support.TMP / "reports"):
            scores = evaluate.retrieval(args)
        self.assertGreaterEqual(scores["auto"]["recall5"], 5, scores)
        self.assertTrue(list((support.TMP / "reports").glob("retrieval-*.md")))

    def test_sources_toml(self):
        p = config.paths()["sources"]
        p.write_text('[[source]]\nmatch = "NUMERICAL-methods-demo"\nshort = "Demo notes"\npage_offset = 3\n'
                     'year = 2026\n', encoding="utf-8")
        try:
            self.assertEqual(sources.apply(), 1)
            s = demo_source()
            self.assertEqual((s["short"], s["page_offset"], s["year"]), ("Demo notes", 3, "2026"))
            p.write_text('[[source]]\nshort = "no match field"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "no match"):
                sources.apply()
            p.write_text('[[source]]\nmatch = "demo"\nkind = "chapter"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "kind"):
                sources.apply()
        finally:
            p.unlink(missing_ok=True)
            store.update_source(self.source["id"], short=self.source["short"],
                                page_offset=self.source["page_offset"], year=self.source["year"])

    def test_sources_template(self):
        p = config.paths()["sources"]
        try:
            self.assertTrue(sources.write_template())
            self.assertFalse(sources.write_template())  # never overwrites
            self.assertEqual(sources.entries(), [])  # the example in it is commented out
        finally:
            p.unlink(missing_ok=True)


class Viewer(unittest.TestCase):
    def test_default_viewer(self):
        cmd = server.viewer_command(__file__, 7)
        if sys.platform == "win32":
            self.assertIn("msedge", cmd)
            self.assertIn("#page=7", cmd)
        else:
            self.assertEqual(cmd, ["open" if sys.platform == "darwin" else "xdg-open", str(Path(__file__).resolve())])

    def test_your_own_viewer(self):
        pdf = support.TMP / "a folder" / "a book.pdf"
        with mock.patch.dict(config.load()["viewer"], {"pdf_command": 'okular -p {page} "{path}"'}):
            cmd = server.viewer_command(str(pdf), 7)
        if sys.platform == "win32":
            self.assertEqual(cmd, f'okular -p 7 "{pdf.resolve()}"')
        else:
            self.assertEqual(cmd, ["okular", "-p", "7", str(pdf.resolve())])


if __name__ == "__main__":
    unittest.main()
