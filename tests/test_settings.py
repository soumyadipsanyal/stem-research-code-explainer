import support  # noqa: F401  (first: it sets up the test settings)

import contextlib
import io
import os
import shutil
import tomllib
import unittest
from unittest import mock

from rlib import config, prompts, wizard


def init(name: str, full: bool = False, **kw):
    """(the settings file that setup writes, what it prints)"""
    dest, out = support.TMP / name / "config.toml", io.StringIO()
    with contextlib.redirect_stdout(out), mock.patch.object(wizard.embed, "installed", return_value=full), \
            mock.patch.object(wizard, "nvidia_gpu", return_value=("a graphics card", 8.0)):
        wizard.run(path=dest, interactive=False, **kw)
    return dest, out.getvalue()


class Settings(unittest.TestCase):
    def test_your_settings_over_the_defaults(self):
        cfg = config.load()
        self.assertEqual(cfg["profile"]["field"], "numerical analysis")  # from the test's config.toml
        self.assertEqual(cfg["embed"]["model"], "hash")
        self.assertEqual(cfg["search"]["top_k"], 5)  # not in it: from config.example.toml
        self.assertEqual(cfg["ollama"]["keep_alive"], "15m")

    def test_library_folder_is_next_to_the_settings(self):
        self.assertEqual(config.paths()["library"], support.TMP / "library")
        for name in ("inbox", "books", "papers", "converted"):
            self.assertTrue(config.paths()[name].is_dir(), name)

    def test_missing_settings_file_says_what_to_do(self):
        os.environ["RLIB_CONFIG"] = str(support.TMP / "nowhere" / "config.toml")
        config.load.cache_clear()
        try:
            with self.assertRaisesRegex(config.ConfigError, "rlib init"):
                config.load()
        finally:
            os.environ["RLIB_CONFIG"] = str(support.CONFIG)
            config.load.cache_clear()


class Prompts(unittest.TestCase):
    def test_profile_is_filled_in(self):
        self.assertIn("numerical analysis", prompts.system("query"))
        explain = prompts.system("explain")
        self.assertIn("British English", explain)
        self.assertNotIn("{language}", explain)
        self.assertNotIn("{field}", explain)

    def test_your_own_copy_wins(self):
        folder = config.paths()["prompts"]
        try:
            written = prompts.export()
            self.assertEqual(sorted(p.name for p in written), ["ask.txt", "explain.txt", "query.txt"])
            (folder / "ask.txt").write_text("Answer in {language} about {field}; keep \\frac{a}{b}.", encoding="utf-8")
            self.assertEqual(prompts.system("ask"), "Answer in British English about numerical analysis; keep \\frac{a}{b}.")
            self.assertEqual(prompts.export(), [])  # never overwrites your copies
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        self.assertEqual(prompts.template("ask"), prompts.ASK)

    def test_claude_code_is_told_the_subject(self):
        from rlib import mcp_server

        self.assertIn("numerical analysis", mcp_server._instructions())


class Init(unittest.TestCase):
    def test_writes_the_answers_and_keeps_everything_else(self):
        dest, _ = init("init", field="fluid dynamics", language="German", model="qwen3.5:4b")
        text = dest.read_text(encoding="utf-8")
        self.assertIn("# Research Library settings.", text)  # the explanations stay
        got = tomllib.loads(text)
        self.assertEqual((got["profile"]["field"], got["profile"]["language"], got["ollama"]["model"]),
                         ("fluid dynamics", "German", "qwen3.5:4b"))
        defaults = tomllib.loads(config.DEFAULTS.read_text(encoding="utf-8"))
        got["profile"].update(field=defaults["profile"]["field"], language=defaults["profile"]["language"])
        got["ollama"]["model"] = defaults["ollama"]["model"]
        self.assertEqual(got, defaults)

    def test_never_replaces_your_settings_unasked(self):
        dest = support.TMP / "init-existing" / "config.toml"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("[profile]\nfield = \"mine\"\n", encoding="utf-8")
        self.assertIn("already exists", init("init-existing")[1])
        self.assertEqual(dest.read_text(encoding="utf-8"), "[profile]\nfield = \"mine\"\n")

    def test_the_same_settings_for_both_versions(self):
        (small, said), (full, said_full) = init("small"), init("full", full=True)
        self.assertEqual(small.read_text(encoding="utf-8"), full.read_text(encoding="utf-8"))
        self.assertIn("This is the small version", said)
        self.assertNotIn("graphics card", said)  # it needs none
        self.assertIn("a graphics card with 8 GB", said_full)
        self.assertIn("choose a smaller model", said_full)

    def test_set_value_keeps_comments(self):
        text = '[a]\nkey = "old"   # a note\n\n[b]\nkey = "other"\n'
        self.assertEqual(wizard.set_value(text, "a", "key", 'new "quoted"'),
                         '[a]\nkey = "new \\"quoted\\""   # a note\n\n[b]\nkey = "other"\n')
        with self.assertRaises(KeyError):
            wizard.set_value(text, "c", "key", 1)


if __name__ == "__main__":
    unittest.main()
