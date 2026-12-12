"""'python -m rlib init': make config.toml from config.example.toml with a few answers."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import config, embed
from .ollama_paths import find_ollama, has_model

DEFAULT_FIELD = "mathematics or physics"
DEFAULT_LANGUAGE = "English"
DEFAULT_MODEL = "qwen3.5:9b"
# With the default model (num_ctx 12288) and both search models loaded, the whole app used about 10.5 GB of
# GPU memory in testing.
APP_GPU_GB = 10.5


def set_value(text: str, section: str, key: str, value) -> str:
    """Set `key = value` in [section] of the TOML text, keeping comments and layout."""
    current = None
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and not s.startswith("[["):
            current = s.strip("[]").strip()
        elif current == section and re.match(rf"{re.escape(key)}\s*=", s):
            indent = line[: len(line) - len(line.lstrip())]
            m = re.search(r"\s+#.*$", line.rstrip("\r\n"))  # keep a trailing comment
            lines[i] = f"{indent}{key} = {json.dumps(value, ensure_ascii=False)}{m.group(0) if m else ''}\n"
            return "".join(lines)
    raise KeyError(f"no '{key}' in [{section}] of {config.DEFAULTS.name}")


def nvidia_gpu() -> tuple[str, float] | None:
    """(name, memory in GB) of the first NVIDIA GPU, or None."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=15).stdout
        name, mib = out.strip().splitlines()[0].rsplit(",", 1)
        return name.strip(), float(mib) / 1024
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def python_command() -> str:
    """How to call this app's Python in printed instructions."""
    if (config.ROOT / ".venv").exists():
        return str(Path(".venv") / ("Scripts" if sys.platform == "win32" else "bin") / "python")
    return "python"


def _ask(question: str, default: str, interactive: bool) -> str:
    if not interactive:
        return default
    try:
        answer = input(f"{question} [{default}]: ").strip()
    except EOFError:
        answer = ""
    return answer or default


def ollama_report(url: str, model: str, search_folders=()) -> list[str]:
    """Lines saying whether Ollama and the model are ready, and what to do if not."""
    import httpx

    py = python_command()
    try:
        names = {m.get("name") for m in httpx.get(url.rstrip("/") + "/api/tags", timeout=2).json().get("models", [])}
        have = model in names or f"{model}:latest" in names
        return [f"Ollama is running at {url}." + ("" if have else f" Download the model with: {py} -m rlib pull {model}")]
    except (httpx.HTTPError, ValueError):
        pass
    exe, models = find_ollama(model, search_folders)
    if not exe:
        return ["Ollama was not found. Install it from https://ollama.com/download, then download the model",
                f"with: {py} -m rlib pull {model}"]
    lines = [f"Ollama found at {exe}. The server starts it when needed."]
    if not (models and has_model(models, model)):
        lines.append(f"Download the model with: {py} -m rlib pull {model}")
    return lines


def run(path: Path | None = None, interactive: bool = True, force: bool = False,
        field: str | None = None, language: str | None = None, model: str | None = None) -> Path:
    """Write config.toml (or `path`) from config.example.toml with the answers. Returns the path.
    Nothing in it depends on the version installed: its "auto" settings use whatever is there."""
    path = Path(path) if path else config.config_file()
    full = embed.installed()
    if path.exists() and not force:
        print(f"{path} already exists. Edit it, or run 'python -m rlib init --force' to start again.")
        return path
    if interactive:
        print("Research Library setup. Press Enter to keep the suggestion in brackets.\n")
    field = field or _ask("What is your research about, in a few words? (used in the prompts)",
                          DEFAULT_FIELD, interactive)
    language = language or _ask("Language and spelling of the answers", DEFAULT_LANGUAGE, interactive)
    if full:
        gpu = nvidia_gpu()
        if gpu:
            print(f"GPU: {gpu[0]} with {gpu[1]:.0f} GB of memory.")
            if gpu[1] < 12:
                print(f"With {DEFAULT_MODEL} the app needs about {APP_GPU_GB} GB of GPU memory. With less, choose a "
                      "smaller model from https://ollama.com/library.")
        model = model or _ask("Ollama model that writes search queries and answers", DEFAULT_MODEL, interactive)
    model = model or DEFAULT_MODEL

    text = config.DEFAULTS.read_text(encoding="utf-8")
    for section, key, value in (("profile", "field", field), ("profile", "language", language),
                                ("ollama", "model", model)):
        text = set_value(text, section, key, value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"\nWrote {path}")
    if path == config.config_file():
        config.load.cache_clear()
        cfg = config.load()  # also makes the library folders
        print(f"Your library: {config.paths()['library']}")
        if full:
            for line in ollama_report(cfg["ollama"]["url"], model, cfg["ollama"].get("search_folders") or []):
                print(line)
    py = python_command()
    print(f"""
Next:
  {py} -m rlib demo          a small sample PDF to try things on (or put your own PDFs in library/inbox)
  {py} -m rlib ingest        convert and index what is in the inbox
  Then install the VS Code extension (README.md, "Getting started", step 3) and press Ctrl+Alt+T in a code file.
  {py} -m rlib claude-code   make the library available to Claude Code""")
    if not full:
        print("This is the small version: it finds the passages for your code. Written explanations (Ctrl+Alt+E) need a\n"
              'language model as well: see "Written explanations" in README.md.')
    return path
