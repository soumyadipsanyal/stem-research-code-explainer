"""Saved links are JavaScript (vscode-extension/links.js), and so are their tests: this runs them with Node.js."""
import shutil
import subprocess
import unittest
from pathlib import Path

NODE = shutil.which("node")
VERSION = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout if NODE else ""  # v22.1.0


class SavedLinks(unittest.TestCase):
    @unittest.skipUnless(VERSION and int(VERSION[1:].split(".")[0]) >= 18, "there is no Node.js 18 or newer; the app does without it")
    def test_with_node(self):
        run = subprocess.run([NODE, "--test", str(Path(__file__).with_name("links.test.js"))], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
