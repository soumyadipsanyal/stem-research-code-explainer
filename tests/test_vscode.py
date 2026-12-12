"""The VS Code extension: what is in its package, and how it gets into VS Code (a stand-in here)."""
import support  # noqa: F401  (first: it sets up the test settings)

import contextlib
import io
import json
import os
import re
import shutil
import sys
import unittest
import zipfile
from unittest import mock

import rlib
from rlib import __main__ as cli
from rlib import config, vscode

CODE = "code.cmd" if sys.platform == "win32" else "code"
# It notes what it was asked to do, if the package is where it was told.
STAND_IN = '@if exist %2 echo %*> "%~dp0said.txt"\n' if sys.platform == "win32" else \
    '#!/bin/sh\ntest -f "$2" && echo "$@" > "${0%/*}/said.txt"\n'


class Extension(unittest.TestCase):
    def setUp(self):
        """Work on a copy of the extension, in a folder whose name is hard on Windows' command prompt."""
        self.place = support.TMP / "R&D (100%)"
        shutil.copytree(vscode.FOLDER, self.place / "ext", ignore=shutil.ignore_patterns("node_modules", "*.vsix"))
        self.addCleanup(shutil.rmtree, self.place)
        self.enterContext(mock.patch.object(vscode, "FOLDER", self.place / "ext"))
        self.enterContext(mock.patch.dict(os.environ, PATH=str(self.place)))

    def install(self) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as end:
            cli.main(["vscode"])
        return end.exception.code, out.getvalue()

    def test_the_package_has_what_the_panel_loads(self):
        for left_over in ("node_modules/katex/katex.js", "research-library-0.2.0.vsix"):  # from an earlier version
            (self.place / "ext" / left_over).parent.mkdir(parents=True, exist_ok=True)
            (self.place / "ext" / left_over).write_text("old")
        with zipfile.ZipFile(vscode.package()) as z:
            names = z.namelist()
            about = json.loads(z.read("extension/package.json"))
            program, style = (z.read(f"extension/{name}").decode("utf-8") for name in ("extension.js", "lib/katex/katex.min.css"))
            parts = [f"{name}.js" for name in re.findall(r'require\("\./(\w+)"\)', program)]
            page = z.read("extension/pageview.js").decode("utf-8")
        files = lambda text: ["/".join(re.findall(r'"(.+?)"', names)) for names in re.findall(r"\$\{u\((.+?)\)\}", text)]  # noqa: E731
        panel = [*files(program), *(f"media/{name}" for name in files(page))]
        fonts = re.findall(r"url\((fonts/[^)]+\.woff2)\)", style)
        self.assertEqual((len(panel), len(parts), len(fonts)), (5 + 2, 3, 20))
        for name in (*panel, *parts, *(f"lib/katex/{f}" for f in fonts), about["main"].removeprefix("./"), "links.js", "media/icon.svg",
                     "README.md", "LICENSE", "lib/katex/LICENSE", "lib/katex/fonts/OFL.txt", "lib/marked/LICENSE"):
            self.assertEqual(names.count(f"extension/{name}"), 1, name)
        self.assertEqual([n for n in names if "node_modules" in n or n.endswith(".vsix")], [])
        settings = about["contributes"]["configuration"]["properties"]
        self.assertEqual(settings["researchLibrary.projectFolder"]["default"], str(config.ROOT))

    def test_the_page_has_its_name_in_the_settings(self):
        """VS Code locks the part of the window with the page, and opens the page again, by its name."""
        about = json.loads((vscode.FOLDER / "package.json").read_text(encoding="utf-8"))
        name = re.search(r'const TYPE = "(.+?)"', (vscode.FOLDER / "pageview.js").read_text(encoding="utf-8"))[1]
        self.assertIn(f"onWebviewPanel:{name}", about["activationEvents"])
        self.assertEqual(about["contributes"]["configurationDefaults"]["workbench.editor.autoLockGroups"], {f"mainThreadWebview-{name}": True})

    def test_the_versions_agree(self):
        about = json.loads((vscode.FOLDER / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(about["version"], rlib.__version__)

    def test_installing(self):
        (self.place / CODE).write_text(STAND_IN)
        (self.place / CODE).chmod(0o755)
        status, said = self.install()
        self.assertEqual((status, said), (0, "The extension is in VS Code. If VS Code is open, restart it.\n"))
        self.assertEqual((self.place / "said.txt").read_text().split(), ["--install-extension", vscode.NAME, "--force"])

    def test_without_vs_code(self):
        with mock.patch.object(vscode, "find_code", return_value=None):
            status, said = self.install()
        self.assertEqual(status, 1)
        self.assertIn(f"Install from VSIX, and choose {self.place / 'ext' / vscode.NAME}", said)

    def test_vs_code_that_is_not_on_the_path(self):
        self.assertFalse((self.place / CODE).exists())
        with mock.patch.object(vscode.os.path, "isfile", return_value=True):  # it is where it usually is
            found = vscode.find_code()
        self.assertTrue(os.path.isabs(found) and found.endswith(CODE), found)
        self.assertNotIn("%LOCALAPPDATA%", found)


if __name__ == "__main__":
    unittest.main()
