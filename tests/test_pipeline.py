"""The whole path from a PDF to cited search results, on the demo notes."""
import support  # noqa: F401  (first: it sets up the test settings)

import argparse
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from rlib import __main__ as cli
from rlib import config, convert, demo, embed, engine, evaluate, ingest, llm, mcp_server, prompts, search, server, sources, store

METROPOLIS = (config.ROOT / "demo" / "code" / "metropolis.py").read_text(encoding="utf-8")


def setting(section: str, **values):
    """A setting changed for the length of a with statement."""
    return mock.patch.dict(config.load()[section], values)


def demo_source():
    return next((s for s in store.sources() if Path(s["path"]).name == demo.FILE_NAME), None)


class WithDemo(unittest.TestCase):
    """The demo notes are in the library."""

    @classmethod
    def setUpClass(cls):
        store.init()
        if demo_source() is None:
            demo.build()
            ingest.scan_inbox()
        cls.source = demo_source()
        assert cls.source, "the demo PDF was not ingested"


class DemoLibrary(WithDemo):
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


class TwoVersions(WithDemo):
    """The small version searches by keywords and needs no models. The full one can take over its library."""

    def test_the_small_version_does_without_models(self):
        self.assertEqual((search.method(), convert.engine()), ("keywords", "pymupdf"))
        self.assertEqual(len(store.without_vectors()), self.source["chunks"])
        res = search.search("trapezoidal rule error", k=3)
        self.assertEqual(res["method"], "keywords")
        self.assertEqual({r["engine"] for r in res["results"]}, {"pymupdf"})

    def test_auto_takes_the_models_only_with_a_graphics_card(self):
        with setting("search", method="auto"), setting("convert", engine="auto"), \
                mock.patch.object(convert, "marker_installed", return_value=True):
            for gpu, found in ((True, ("models", "marker")), (False, ("keywords", "pymupdf"))):
                with mock.patch.object(embed, "on_gpu", return_value=gpu):
                    self.assertEqual((search.method(), convert.engine()), found)

    def test_accents_do_not_matter_in_a_search(self):
        for query in ("Métropolis algorithm", "metropolis algorithm"):
            self.assertEqual(search.search(query, k=1)["results"][0]["section"], "1.2", query)

    def test_settings_that_cannot_work_say_why(self):
        with setting("search", method="fast"), self.assertRaisesRegex(config.ConfigError, '"keywords" or "models"'):
            search.method()
        with self.assertRaisesRegex(config.ConfigError, "unknown PDF converter"):
            convert.engine("word")
        with mock.patch.object(convert, "marker_installed", return_value=False), \
                self.assertRaisesRegex(config.ConfigError, "full version"):
            convert.engine("marker")
        with setting("search", method="models"), setting("embed", model="BAAI/bge-m3"), \
                mock.patch.object(embed, "installed", return_value=False), \
                self.assertRaisesRegex(config.ConfigError, "full version"):
            search.method()

    def test_a_small_library_becomes_a_full_one(self):
        try:
            with setting("search", method="models"):
                self.assertEqual(ingest.add_missing_vectors(), self.source["chunks"])
                self.assertEqual(ingest.add_missing_vectors(), 0)
                res = search.search("Metropolis rule detailed balance acceptance probability", k=5)
                self.assertEqual((res["method"], res["results"][0]["section"]), ("models", "1.2"))
        finally:
            ingest.reindex(self.source["id"])
        self.assertEqual(len(store.without_vectors()), self.source["chunks"])  # keywords again: none were made

    def test_reading_the_pdfs_again_with_the_other_converter(self):
        latex = [convert.Page(2, "## 1.2 The Metropolis rule\n\nAccept with probability $\\min(1, e^{-x})$. " + "More words. " * 30)]
        try:
            with mock.patch.object(convert, "marker_installed", return_value=True), \
                    mock.patch.object(convert, "convert", return_value=latex) as made:
                ingest.reindex(self.source["id"], "marker")
                self.assertEqual((demo_source()["engine"], demo_source()["chunks"]), ("marker", 1))
                ingest.reindex()  # stays with the converter the source has, and its text is kept
                self.assertEqual((demo_source()["engine"], made.call_count), ("marker", 1))
            self.assertEqual(search.search("Metropolis", k=1)["results"][0]["engine"], "marker")
        finally:
            ingest.reindex(self.source["id"], "pymupdf")
        self.assertEqual((demo_source()["engine"], demo_source()["chunks"]), ("pymupdf", self.source["chunks"]))

    def test_a_failed_reindex_keeps_the_old_passages(self):
        for pages in ({"side_effect": OSError("broken file")}, {"return_value": [convert.Page(1, "")]}):
            with mock.patch.object(ingest, "_pages", **pages), self.assertLogs("rlib.ingest", "ERROR"):
                self.assertEqual(ingest.reindex(), ["Numerical methods"])
            self.assertEqual(demo_source()["chunks"], self.source["chunks"])

    def test_commands_that_can_do_nothing_say_so(self):
        sid = str(self.source["id"])
        for command in (["edit", "99", "--title", "Other"], ["edit", sid], ["edit", sid, "--pdf-page", "5"], ["remove", "99"],
                        ["reindex", "99"], ["compare", "missing.pdf"]):
            with self.subTest(command), self.assertRaises(SystemExit) as stop:
                cli.main(command)
            self.assertIsInstance(stop.exception.code, str)
        self.assertEqual(demo_source()["title"], self.source["title"])

    def test_a_pdf_without_text(self):
        doc = pymupdf.open()
        doc.new_page()
        pdf = config.paths()["inbox"] / "scan-without-text.pdf"
        doc.save(pdf)
        with self.assertLogs("rlib.ingest", "ERROR") as log:
            self.assertEqual(ingest.scan_inbox(), [])
        self.assertIn("OCRmyPDF", log.output[0])
        self.assertTrue((config.paths()["failed"] / pdf.name).exists())

    def test_doctor(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(embed, "installed", return_value=False):
            cli.main(["doctor"])
        for text in ("small version", "search: by keywords", "read by PyMuPDF", "server: not running", "1 sources"):
            self.assertIn(text, out.getvalue())

    def test_stopping_a_server_that_is_not_there(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["stop"])
        self.assertEqual(out.getvalue(), "Server was not running.\n")

    def test_what_the_server_says_about_itself(self):
        server._warm()
        health = server.health()
        self.assertEqual((health["search"], health["search_ready"], health["llm_ready"], health["llm_error"]),
                         ("keywords", True, False, None))
        self.assertEqual(health["chunks"], self.source["chunks"])


class Writer:
    """Stands in for a language model."""
    label = "stand-in"

    def __init__(self, text="", error=None):
        self.text, self.error, self.asked = text, error, []

    def stream(self, system, user, **_):
        self.asked.append(user)
        if self.error:
            raise self.error
        yield from re.findall(r"\S+\s*", self.text)

    def complete(self, system, user, **kw):
        return "".join(self.stream(system, user, **kw))


class Shortcuts(WithDemo):
    """What the three shortcuts send to the panel, with and without a language model."""

    def setUp(self):
        patch = mock.patch.object(llm.OLLAMA, "reachable", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def run_mode(self, mode, **kw):
        events = list(engine.run(mode, kw.pop("code", METROPOLIS), "metropolis.py", "python", **kw))
        self.assertEqual(sum(e.get("stage") == "final" for e in events), 1 if events[0]["type"] == "results" else 0)
        return events, [e.get("stage") or e["type"] for e in events]

    def test_theory_without_a_language_model(self):
        events, kinds = self.run_mode("theory")
        self.assertEqual(kinds, ["final", "done"])  # and nothing about a model that is missing
        self.assertEqual(events[0]["results"][0]["section"], "1.2")

    def test_explain_and_ask_without_a_language_model(self):
        for mode, more in (("explain", {}), ("ask", {"question": "Why is the acceptance rule right?"})):
            events, kinds = self.run_mode(mode, **more)
            self.assertEqual(kinds, ["final", "note", "done"])
            self.assertIn("passages only", events[1]["text"])
            self.assertIn("Written explanations", events[1]["text"])
        with setting("llm", explain_backend="none"):
            events, kinds = self.run_mode("explain")
            self.assertEqual(kinds, ["final", "note", "done"])
            self.assertIsNone(server.health()["explain_backend"])

    def test_theory_with_a_query_from_a_language_model(self):
        writer = Writer("Newton's method for the roots of an equation\nand a second line")
        with mock.patch.object(llm, "query_backend", return_value=writer):
            events, kinds = self.run_mode("theory")
        self.assertEqual(kinds, ["quick", "final", "done"])
        self.assertEqual(events[1]["query"], "Newton's method for the roots of an equation")
        self.assertIn("metropolis.py", writer.asked[0])

    def test_a_query_model_that_is_missing(self):
        for error, choice, kinds in ((llm.NotSetUp("no model"), "auto", ["quick", "final", "done"]),
                                     (llm.NotSetUp("no model"), "ollama", ["quick", "final", "note", "done"]),
                                     (llm.BackendError("broken"), "auto", ["quick", "final", "note", "done"])):
            with mock.patch.object(llm, "query_backend", return_value=Writer(error=error)), setting("llm", query_backend=choice):
                self.assertEqual(self.run_mode("theory")[1], kinds, (error, choice))

    def test_the_answer_comes_from_the_passages(self):
        writer = Writer("**What it implements** the rule [1].")
        with mock.patch.object(llm, "explain_backend", return_value=(writer, None)):
            events, kinds = self.run_mode("explain")
        self.assertEqual("".join(e["text"] for e in events if e["type"] == "token"), writer.text)
        self.assertEqual((kinds[0], kinds[-1], events[-1]["backend"]), ("final", "done", "stand-in"))
        self.assertIn("plain text taken from the PDF", writer.asked[0])  # so that it does not make up LaTeX

    def test_nothing_to_go_on(self):
        self.assertEqual(self.run_mode("ask", question=" ")[1], ["error"])
        self.assertEqual(self.run_mode("theory", code=" ")[1], ["error"])
        self.assertEqual(self.run_mode("ask", code="", question="photosynthesis chlorophyll")[1], ["final", "token", "done"])


class PlainTextFormulas(unittest.TestCase):
    """Whoever reads a passage is told when its formulas are plain text."""
    ROWS = [{"id": n, "citation": f"Smith, p. {n}", "heading": "", "labels": "", "text": "E = mc^2", "engine": e}
            for n, e in ((1, "marker"), (2, "pymupdf"))]

    def test_language_model(self):
        self.assertIn("The formulas in [2] are plain text", prompts.explain_user("", "", "", self.ROWS, "Why?"))
        self.assertNotIn("plain text", prompts.explain_user("", "", "", self.ROWS[:1], "Why?"))

    def test_claude_code(self):
        text = mcp_server._fmt(self.ROWS)
        self.assertIn("chunk_id=2 | Smith, p. 2 |  | plain text", text)
        self.assertIn(mcp_server.PLAIN, text)
        self.assertNotIn("plain text", mcp_server._fmt(self.ROWS[:1]))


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
