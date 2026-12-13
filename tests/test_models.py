"""Loading the AI models of the full version. Stand-ins take the place of Marker and the search models, so that this
needs neither of them."""
import support  # noqa: F401  (first: it sets up the test settings)

import contextlib
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from rlib import config, convert, embed, ingest, llm, server


def module(name: str, **names) -> dict:
    m = types.ModuleType(name)
    vars(m).update(names)
    return {name: m}


class OneAtATime(unittest.TestCase):
    def setUp(self):
        self.loaded = []       # in this order
        self.together = []     # what was loading when something else began to load
        self.now = None
        self.began = threading.Event()

    @contextlib.contextmanager
    def loading(self, what: str):
        if self.now:
            self.together.append((self.now, what))
        self.now = what
        self.began.set()
        time.sleep(0.1)  # time for another thread to get in between
        self.now = None
        self.loaded.append(what)
        yield

    def stand_ins(self) -> dict:
        def model(what):
            def load(folder, **_):
                with self.loading(what):
                    m = mock.MagicMock(name=what)
                    m.encode.return_value = [[1.0]]
                    m.predict.return_value = [1.0]
                    return m
            return load

        def create_model_dict():
            with self.loading("Marker"):
                return {}

        return {
            **module("huggingface_hub", snapshot_download=lambda name, **_: str(self.folder)),
            **module("sentence_transformers", SentenceTransformer=model("embedder"), CrossEncoder=model("reranker")),
            **module("marker.config.parser", ConfigParser=None),
            **module("marker.converters.pdf", PdfConverter=None),
            **module("marker.models", create_model_dict=create_model_dict),
            **module("marker.output", text_from_rendered=None),
        }

    def test_a_pdf_that_waits_at_the_start_is_read_after_the_search_models_are_there(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.ExitStack() as patches:
            self.folder = Path(folder)
            for name in ("modules.json", "config.json"):
                (self.folder / name).write_text("{}", encoding="utf-8")
            for p in (mock.patch.dict(sys.modules, self.stand_ins()),
                      mock.patch.dict(config.load()["embed"], model="embedder", reranker="reranker"),
                      mock.patch.dict(config.load()["search"], method="models"),
                      mock.patch.dict(server.STATE),
                      mock.patch.multiple(embed, _embedder=None, _reranker=None, installed=lambda: True, device=lambda: "cpu"),
                      mock.patch.object(convert, "_MARKER", None),
                      mock.patch.object(ingest, "add_missing_vectors", return_value=0),
                      mock.patch.object(llm, "query_backend", return_value=None)):
                patches.enter_context(p)
            start = threading.Thread(target=server._warm, daemon=True)
            start.start()
            self.assertTrue(self.began.wait(10))  # the first search model is loading, and now the inbox is looked at
            convert._load_marker()
            start.join(10)
            self.assertTrue(server.STATE["search_ready"])
        self.assertEqual(self.together, [])
        self.assertEqual(self.loaded, ["embedder", "reranker", "Marker"])

    def test_a_search_does_not_wait_while_marker_loads(self):
        found = []
        with mock.patch.multiple(embed, _embedder="embedder", _reranker="reranker"), \
                mock.patch.dict(config.load()["embed"], reranker="reranker"), \
                embed.LOADING:  # as _load_marker has it
            searching = threading.Thread(target=lambda: found.extend((embed.embedder(), embed.reranker())), daemon=True)
            searching.start()
            searching.join(10)
            self.assertEqual(found, ["embedder", "reranker"])


class FromItsFolder(unittest.TestCase):
    """A model that was downloaded before is loaded from its folder, without asking huggingface.co."""

    def load(self, snapshot_download, error=None) -> list[str]:
        """What the model was loaded from, in turn. Loading it from its folder gives the error."""
        tried = []

        def model(where, **_):
            tried.append(where)
            if error and where != "a/model":
                raise error
            return where

        with mock.patch.dict(sys.modules, module("huggingface_hub", snapshot_download=snapshot_download)):
            embed._load(model, "a/model", "modules.json", device="cpu")
        return tried

    def test_where_a_model_is_loaded_from(self):
        def nowhere(name, **_):
            raise FileNotFoundError("never downloaded")

        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.load(nowhere), ["a/model"])
            self.assertEqual(self.load(lambda name, **_: folder), ["a/model"])  # the download had only begun
            (Path(folder) / "modules.json").write_text("[]", encoding="utf-8")
            self.assertEqual(self.load(lambda name, **_: folder), [folder])
            for missing in (OSError("no weights"), ValueError("no tokenizer"), TypeError("no pooling")):
                self.assertEqual(self.load(lambda name, **_: folder, missing), [folder, "a/model"])
            with self.assertRaisesRegex(RuntimeError, "out of memory"):  # asking huggingface.co would not help
                self.load(lambda name, **_: folder, RuntimeError("CUDA out of memory"))


if __name__ == "__main__":
    unittest.main()
