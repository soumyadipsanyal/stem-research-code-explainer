import support  # noqa: F401  (first: it sets up the test settings)

import os
import shutil
import tomllib
import unittest

from rlib import config, prompts, wizard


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
        dest = support.TMP / "init" / "config.toml"
        wizard.run(path=dest, interactive=False, field="fluid dynamics", language="German", model="qwen3.5:4b")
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
        wizard.run(path=dest, interactive=False)
        self.assertEqual(dest.read_text(encoding="utf-8"), "[profile]\nfield = \"mine\"\n")

    def test_set_value_keeps_comments(self):
        text = '[a]\nkey = "old"   # a note\n\n[b]\nkey = "other"\n'
        self.assertEqual(wizard.set_value(text, "a", "key", 'new "quoted"'),
                         '[a]\nkey = "new \\"quoted\\""   # a note\n\n[b]\nkey = "other"\n')
        with self.assertRaises(KeyError):
            wizard.set_value(text, "c", "key", 1)


if __name__ == "__main__":
    unittest.main()
