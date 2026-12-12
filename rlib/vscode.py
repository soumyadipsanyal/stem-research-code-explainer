"""'python -m rlib vscode': put the extension into VS Code.

VS Code installs an extension from a package: a zip file with the extension in a folder called "extension". This makes
the package from vscode-extension/ as it is now. So it needs neither Node.js nor a download, and the changes you make to
the panel are in it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from . import config

FOLDER = config.ROOT / "vscode-extension"
NAME = "research-library.vsix"


def package() -> Path:
    """Make the package. It names this app's folder, so that the extension does not have to ask for it."""
    about = json.loads((FOLDER / "package.json").read_text(encoding="utf-8"))
    about["contributes"]["configuration"]["properties"]["researchLibrary.projectFolder"]["default"] = str(config.ROOT)
    with zipfile.ZipFile(FOLDER / NAME, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("extension/package.json", json.dumps(about, indent=2, ensure_ascii=False))
        for path in sorted(FOLDER.rglob("*")):
            name = path.relative_to(FOLDER)
            if path.is_file() and name.parts[0] not in ("package.json", "node_modules") and path.suffix != ".vsix":
                z.write(path, f"extension/{name.as_posix()}")
    return FOLDER / NAME


def find_code() -> str | None:
    """VS Code's command. It is not always on PATH: on a Mac, VS Code puts it there only when you ask for it."""
    if sys.platform == "win32":
        usual = [os.path.expandvars(rf"{place}\Microsoft VS Code\bin\code.cmd")
                 for place in (r"%LOCALAPPDATA%\Programs", "%ProgramFiles%")]
        return shutil.which("code.cmd") or next(filter(os.path.isfile, usual), None)
    app = "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"
    return shutil.which("code") or next(filter(os.path.isfile, (app, os.path.expanduser("~") + app)), None)


def install() -> int:
    path, code = package(), find_code()
    if code:
        # By name, from its own folder: Windows runs code.cmd in the command prompt, which trips over an & in a path.
        if subprocess.run([code, "--install-extension", NAME, "--force"], cwd=path.parent).returncode == 0:
            print("The extension is in VS Code. If VS Code is open, restart it.")
            return 0
        print("VS Code did not install the extension. It says why above.")
    else:
        print("VS Code was not found.")
    print("To install the extension yourself, in VS Code or an editor made from it (VSCodium, Cursor): Extensions, the ...\n"
          f"menu, Install from VSIX, and choose {path}")
    return 1
