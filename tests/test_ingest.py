"""Adding PDFs: where a file goes that cannot be read, or that another program has open."""
import support  # noqa: F401  (first: it sets up the test settings)

import contextlib
import io
import shutil
import sys
import unittest
import weakref
from unittest import mock

import pymupdf

from rlib import __main__ as cli
from rlib import config, convert, ingest, store, textlayer


def put(name: str, text: str, **how):
    """A short PDF in the inbox."""
    doc = pymupdf.open()
    for n in range(2):
        doc.new_page().insert_textbox(pymupdf.Rect(60, 60, 520, 700), f"Page {n + 1}. " + f"{text} " * 20)
    path = config.paths()["inbox"] / name
    doc.save(path, **how)
    doc.close()
    return path


def found(word: str) -> list[str]:
    """Where the library folders have files with this word in their names."""
    return sorted(f"{folder}/{p.name}" for folder in ("inbox", "staging", "papers", "books", "failed")
                  for p in config.paths()[folder].iterdir() if word in p.name)


def to_another_drive(src, dest):
    """What Path.rename does when the two are on different drives."""
    if src != dest:
        raise OSError(18, "Invalid cross-device link")


class Adding(unittest.TestCase):
    def setUp(self):
        store.init()
        self.before = {s["id"] for s in store.sources()}
        self.watcher = ingest.InboxWatcher(1)

    def tearDown(self):
        for s in store.sources():
            if s["id"] not in self.before:
                store.remove_source(s["id"])

    def look(self, times: int) -> None:
        for _ in range(times):
            self.watcher.look()

    def test_a_pdf_that_cannot_be_read(self):
        put("λ secret.pdf", "Whales sing.", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="one", owner_pw="two")
        for name, text in (("letter", "Dear reader"), ("sign-in", "<!DOCTYPE html><html><body><p>Sign in to read this.</p></body></html>")):
            (config.paths()["inbox"] / f"λ {name}.pdf").write_text(text, encoding="utf-8")
        with self.assertLogs("rlib.ingest", "ERROR"):
            self.assertEqual(ingest.scan_inbox(), [])
        self.assertEqual(found("λ"), [f"failed/λ {name}.pdf{note}" for name in ("letter", "secret", "sign-in") for note in ("", ".txt")])
        for name, why in (("letter", "not a PDF"), ("sign-in", "not a PDF"), ("secret", "password")):
            note = (config.paths()["failed"] / f"λ {name}.pdf.txt").read_text(encoding="utf-8")
            self.assertIn(why, note.splitlines()[0])

    def test_the_same_pdf_again(self):
        first = put("krill.pdf", "Krill swim in swarms.").read_bytes()
        self.look(2)
        self.assertEqual(found("krill"), ["papers/krill.pdf"])
        (config.paths()["inbox"] / "KRILL krill.PDF").write_bytes(first)
        self.look(2)
        self.assertEqual(found("krill"), ["failed/KRILL krill.PDF", "failed/KRILL krill.PDF.txt", "papers/krill.pdf"])

    def test_a_pdf_that_is_open_elsewhere_waits(self):
        put("squid.pdf", "Squid change colour.")
        with mock.patch.object(ingest, "_in_use", return_value=True), self.assertLogs("rlib.ingest", "INFO") as log:
            self.look(5)
        self.assertEqual((found("squid"), len(log.output)), (["inbox/squid.pdf"], 1))
        self.look(1)
        self.assertEqual(found("squid"), ["papers/squid.pdf"])

    def test_a_pdf_that_is_opened_while_it_is_read_waits(self):
        put("crab.pdf", "Crabs walk sideways.")
        in_use = iter([False, True, True, True])  # not yet when the reading begins, but when it ends
        with mock.patch.object(ingest, "_move", side_effect=PermissionError("open")), \
                mock.patch.object(ingest, "_in_use", side_effect=lambda pdf: next(in_use)):
            self.look(4)
        self.assertEqual(found("crab"), ["inbox/crab.pdf"])
        self.look(1)
        self.assertEqual(found("crab"), ["papers/crab.pdf"])

    def test_a_crash_while_reading_lets_go_of_the_pdf(self):
        put("prawn.pdf", "Prawns swim backwards.")

        class Part:  # only the garbage collector frees it, and then what it was made from can go too
            def __init__(self, source):
                self.me = self
                weakref.finalize(self, id, source)

        def crash(pdf, engine):  # as PDFium holds a document, its page and the page's text
            text = Part(Part(pymupdf.open(pdf)))  # noqa: F841
            raise RuntimeError("out of memory")

        with mock.patch.object(convert, "convert", side_effect=crash), self.assertLogs("rlib.ingest", "ERROR"):
            self.look(3)
        self.assertEqual(found("prawn"), ["failed/prawn.pdf", "failed/prawn.pdf.txt"])

    def test_a_missing_pdf_is_not_called_damaged(self):
        with self.assertRaisesRegex(Exception, "no such file"):
            textlayer.document(config.paths()["papers"] / "moved away.pdf")

    def test_a_full_disk_is_not_taken_for_an_open_file(self):
        path = put("seal.pdf", "Seals dive deep.")
        with mock.patch.object(ingest.Path, "rename", autospec=True, side_effect=to_another_drive), \
                mock.patch.object(ingest.shutil, "copy2", side_effect=OSError(28, "No space left on device")), \
                self.assertLogs("rlib.ingest", "ERROR") as log:
            self.look(5)
        self.assertEqual((found("seal"), len(log.output)), (["inbox/seal.pdf"], 1))  # said once, and left where it was
        self.assertIn("No space left", log.output[0])
        path.unlink()

    def test_a_bad_pdf_that_stays_is_tried_once(self):
        path = put("eel.pdf", "Eels cross the ocean.")
        with mock.patch.object(ingest, "_move", side_effect=PermissionError("open")), self.assertLogs("rlib.ingest", "ERROR"), \
                mock.patch.object(convert, "convert", side_effect=RuntimeError("bad page")) as tried:
            self.look(5)
        self.assertEqual((found("eel"), tried.call_count), (["inbox/eel.pdf"], 1))
        path.unlink()

    def test_the_ingest_command(self):
        """It works on copies, and a virus scanner that has one open for a moment does not matter. A file that cannot
        be read does not stop the others."""
        folder = support.TMP / "my papers"
        folder.mkdir()
        for name in ("whelk 1.pdf", "whelk 3.PDF"):
            shutil.move(put(name, f"This is {name}."), folder / name)
        (folder / "whelk 2.pdf").write_text("Dear reader", encoding="utf-8")
        with mock.patch.object(ingest, "_in_use", return_value=True), self.assertLogs("rlib.ingest", "ERROR"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["ingest", str(folder)])
        self.assertEqual(found("whelk"), ["failed/whelk 2.pdf", "failed/whelk 2.pdf.txt", "papers/whelk 1.pdf", "papers/whelk 3.PDF"])
        self.assertEqual(len(list(folder.iterdir())), 3)  # yours stay where they are
        self.assertIn("whelk 2.pdf: FAILED: this file is damaged, or it is not a PDF (a copy is in library/failed)", out.getvalue())

    def test_a_running_server_adds_the_inbox_itself(self):
        put("otter.pdf", "Otters hold hands.")
        for library, place in ((str(config.paths()["library"]), "inbox"), ("that of another copy of the app", "papers")):
            answer = mock.Mock(json=lambda: {"library": library, "sources": 3})
            with mock.patch.dict(config.load()["server"], watch_inbox=True), mock.patch("httpx.get", return_value=answer), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main(["ingest"])
            self.assertEqual(found("otter"), [f"{place}/otter.pdf"])
            self.assertEqual("The server is running" in out.getvalue(), place == "inbox")

    @unittest.skipUnless(sys.platform == "win32", "only Windows keeps an open file in its place")
    def test_moving_is_all_or_nothing(self):
        path = put("clam.pdf", "Clams filter water.")
        with open(path, "rb"):
            self.assertTrue(ingest._in_use(path))
            with self.assertRaises(OSError):
                ingest._move(path, config.paths()["papers"] / "clam.pdf")
            self.assertEqual(found("clam"), ["inbox/clam.pdf"])
        self.assertFalse(ingest._in_use(path))
        path.unlink()


if __name__ == "__main__":
    unittest.main()
