"""Finding an Ollama executable and a models folder on this computer.

Needs no settings, so the setup wizard can use it before config.toml exists. Nothing it finds is changed."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

EXE = "ollama.exe" if sys.platform == "win32" else "ollama"
SKIP_DIRS = {".venv", "venv", "node_modules", ".git", "__pycache__", "site-packages", "blobs"}


def _walk(root: str, depth: int):
    root_depth = root.rstrip("\\/").count(os.sep)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if dirpath.count(os.sep) - root_depth >= depth:
            dirnames[:] = []
        yield dirpath, dirnames, filenames


def has_model(models_dir: Path | str, model: str) -> bool:
    name, _, tag = model.partition(":")
    return (Path(models_dir) / "manifests" / "registry.ollama.ai" / "library" / name / (tag or "latest")).exists()


def usual_exes() -> list[str]:
    """Ollama executables on PATH and where its installers put them."""
    places = [shutil.which("ollama") or ""]
    if sys.platform == "win32":
        places.append(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"))
    elif sys.platform == "darwin":
        places += ["/Applications/Ollama.app/Contents/Resources/ollama", "/opt/homebrew/bin/ollama",
                   "/usr/local/bin/ollama"]
    else:
        places += ["/usr/local/bin/ollama", "/usr/bin/ollama"]
    found: list[str] = []
    for p in places:
        if p and os.path.isfile(p) and p not in found:
            found.append(p)
    return found


def find_ollama(model: str, search_folders=()) -> tuple[str, str]:
    """Best guess at (ollama executable, models folder), preferring a models folder that already holds
    `model`. search_folders (for example another app's private copy of Ollama) are searched first, five
    levels deep, then the usual install places. Returns "" for what it cannot find."""
    exes: list[str] = []
    dirs: list[str] = []
    for root in search_folders or ():
        root = os.path.expanduser(str(root))
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in _walk(root, 5):
            if EXE in filenames:
                exes.append(os.path.join(dirpath, EXE))
            # A models folder holds manifests/ and blobs/. Apps name it differently, so don't require
            # "models". (_walk has already dropped blobs/ from dirnames, so check the disk.)
            if "manifests" in dirnames and (os.path.basename(dirpath) == "models"
                                            or os.path.isdir(os.path.join(dirpath, "blobs"))):
                dirs.append(dirpath)
        if exes:
            break
    exes += usual_exes()
    dirs += [os.environ.get("OLLAMA_MODELS", ""), str(Path.home() / ".ollama" / "models")]
    dirs = [d for d in dirs if d and os.path.isdir(d)]
    with_model = [d for d in dirs if has_model(d, model)]
    return (exes[0] if exes else ""), (with_model or dirs or [""])[0]
