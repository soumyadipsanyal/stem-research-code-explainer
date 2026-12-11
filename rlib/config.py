"""Settings: config.example.toml (the defaults, shipped with the app) overlaid with your config.toml.

Your file is config.toml in the app folder, or the file named by the RLIB_CONFIG environment variable.
A setting missing from it takes its value from config.example.toml, so updates can add settings without
touching yours. Relative paths are relative to the folder your config file is in."""
from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = ROOT / "config.example.toml"


class ConfigError(RuntimeError):
    pass


def config_file() -> Path:
    return Path(os.environ.get("RLIB_CONFIG") or ROOT / "config.toml").expanduser().resolve()


def _read(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from e


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


@lru_cache(maxsize=1)
def load() -> dict:
    path = config_file()
    if not path.exists():
        raise ConfigError(f"No settings file at {path}. Run 'python -m rlib init' to make one.")
    cfg = _merge(_read(DEFAULTS), _read(path))
    here = path.parent
    lib = Path(cfg["paths"]["library"]).expanduser()
    if not lib.is_absolute():
        lib = here / lib
    cfg["_paths"] = {
        "config": path,
        "prompts": here / "prompts",
        "library": lib,
        "inbox": lib / "inbox",
        "books": lib / "books",
        "papers": lib / "papers",
        "converted": lib / "converted",
        "failed": lib / "failed",
        "staging": lib / "staging",
        "db": lib / "index.db",
        "sources": lib / "sources.toml",
        "usage": lib / "usage.json",
        "log": lib / "server.log",
    }
    for key in ("inbox", "books", "papers", "converted", "failed", "staging"):
        cfg["_paths"][key].mkdir(parents=True, exist_ok=True)
    return cfg


def paths() -> dict:
    return load()["_paths"]
