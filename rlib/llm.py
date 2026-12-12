"""Chat backends: a local model through Ollama, and Claude. Both stream text, and both are optional: without one,
searches go by the words in the code, and Explain and Ask show the passages without an answer."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime
from typing import Iterator
from urllib.parse import urlparse

import httpx

from . import config, embed, lifetime
from .ollama_paths import find_ollama

log = logging.getLogger("rlib.llm")
_usage_lock = threading.Lock()


class BackendError(RuntimeError):
    pass


class NotSetUp(BackendError):
    """There is no language model to ask. Nothing is broken."""


# ---------------------------------------------------------------- Ollama
# Finding Ollama: see ollama_paths. Keeping it from outliving the server: see lifetime.


class Ollama:
    name = "ollama"

    def __init__(self):
        cfg = config.load()["ollama"]
        self.url = cfg["url"].rstrip("/")
        self.model = cfg["model"]
        self.keep_alive = cfg["keep_alive"]
        self.num_ctx = cfg["num_ctx"]
        self.exe = cfg.get("exe", "")
        self.models_dir = cfg.get("models_dir", "")
        self.proc: subprocess.Popen | None = None
        self._job = None  # from lifetime.start_tied: keeps self.proc from outliving this process
        self._think_ok = True
        self.look_again = 0.0  # when to look for a model again after finding none (see query_backend)

    @property
    def label(self) -> str:
        return f"local {self.model}"

    def _not_set_up(self, why: str) -> NotSetUp:
        self.look_again = time.monotonic() + 300
        return NotSetUp(why)

    def reachable(self) -> bool:
        try:
            return httpx.get(self.url + "/api/version", timeout=1.5).status_code == 200
        except httpx.HTTPError:
            return False

    def ensure_running(self) -> None:
        if self.reachable():
            return
        if self.exe == "auto":
            exe, models = find_ollama(self.model, config.load()["ollama"].get("search_folders") or [])
            if not exe:
                raise self._not_set_up(f"Ollama is not running at {self.url} and was not found on this computer")
            self.exe, self.models_dir = exe, self.models_dir or models
            log.info("using Ollama at %s with models in %s", exe, self.models_dir or "(Ollama's default)")
        elif not self.exe:
            raise self._not_set_up(f"Ollama is not running at {self.url} ([ollama] exe in config.toml is empty, so "
                                   "this app does not start it)")
        u = urlparse(self.url)
        port = u.port or 11434
        env = dict(os.environ, OLLAMA_HOST=f"{u.hostname}:{port}")
        # 'ollama serve' deletes model files that no manifest uses when it starts. The models folder may be
        # shared with another app, and this app must never change it.
        env.setdefault("OLLAMA_NOPRUNE", "1")
        if self.models_dir:
            env["OLLAMA_MODELS"] = self.models_dir
        self.proc, self._job = lifetime.start_tied([self.exe, "serve"], env)
        for _ in range(60):
            if self.reachable():
                return
            if self.proc.poll() is not None:
                raise BackendError(f"Ollama ({self.exe}) stopped at once (exit code {self.proc.returncode}). "
                                   f"Is another program using port {port}?")
            time.sleep(0.5)
        raise BackendError("Started Ollama but it did not answer within 30 s.")

    def warm(self) -> None:
        self.ensure_running()
        # Load with the same num_ctx that stream() asks for; otherwise Ollama loads at its default
        # context and reloads the model on the first real request, which costs several seconds.
        httpx.post(self.url + "/api/generate",
                   json={"model": self.model, "keep_alive": self.keep_alive,
                         "options": {"num_ctx": self.num_ctx}}, timeout=180)

    def unload(self) -> None:
        try:
            httpx.post(self.url + "/api/generate", json={"model": self.model, "keep_alive": 0}, timeout=10)
        except httpx.HTTPError:
            pass

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.unload()
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def stream(self, system: str, user: str, max_tokens: int = 600, temperature: float = 0.2,
               model: str | None = None) -> Iterator[str]:
        self.ensure_running()
        body = {
            "model": model or self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": self.num_ctx},
        }
        if self._think_ok:
            body["think"] = False
        with httpx.stream("POST", self.url + "/api/chat", json=body, timeout=httpx.Timeout(300, connect=5)) as r:
            if r.status_code == 400 and self._think_ok:
                msg = r.read().decode(errors="ignore")
                if "think" in msg:
                    self._think_ok = False
                    yield from self.stream(system, user, max_tokens, temperature, model)
                    return
                raise BackendError(msg)
            if r.status_code == 404:
                raise self._not_set_up(f"Ollama does not have the model {body['model']} (to download it: "
                                       f"python -m rlib pull {body['model']})")
            if r.status_code != 200:
                raise BackendError(f"Ollama error {r.status_code}: {r.read().decode(errors='ignore')[:300]}")
            for line in r.iter_lines():
                if not line:
                    continue
                ev = json.loads(line)
                if "error" in ev:
                    raise BackendError(ev["error"])
                text = ev.get("message", {}).get("content", "")
                if text:
                    yield text
                if ev.get("done"):
                    break

    def complete(self, system: str, user: str, **kw) -> str:
        return "".join(self.stream(system, user, **kw))


# ---------------------------------------------------------------- Claude

def _month() -> str:
    return datetime.now().strftime("%Y-%m")


def usage() -> dict:
    p = config.paths()["usage"]
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def month_spend() -> float:
    return usage().get(_month(), {}).get("usd", 0.0)


def _record(tokens_in: int, tokens_out: int) -> float:
    cfg = config.load()["anthropic"]
    usd = tokens_in / 1e6 * cfg["price_in_per_mtok"] + tokens_out / 1e6 * cfg["price_out_per_mtok"]
    with _usage_lock:
        data = usage()
        m = data.setdefault(_month(), {"requests": 0, "in": 0, "out": 0, "usd": 0.0})
        m["requests"] += 1
        m["in"] += tokens_in
        m["out"] += tokens_out
        m["usd"] = round(m["usd"] + usd, 6)
        config.paths()["usage"].write_text(json.dumps(data, indent=2))
    return usd


class Claude:
    """Claude Messages API over plain HTTP (no SDK, so no version clash with marker's pins)."""

    name = "anthropic"

    def __init__(self):
        cfg = config.load()["anthropic"]
        self.model = cfg["model"]
        self.max_tokens = cfg["max_tokens"]
        self.cap = cfg["monthly_cap_usd"]
        self.last_cost = 0.0
        self._no_thinking_ok = True

    @property
    def label(self) -> str:
        return self.model

    def why_unavailable(self) -> str | None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return "ANTHROPIC_API_KEY is not set"
        if month_spend() >= self.cap:
            return f"monthly cap of ${self.cap:.2f} reached"
        return None

    def stream(self, system: str, user: str, max_tokens: int | None = None, temperature: float = 0.2,
               model: str | None = None) -> Iterator[str]:
        base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
        headers = {
            "x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""),
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        body = {
            "model": model or self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "stream": True,
        }
        if self._no_thinking_ok:
            body["thinking"] = {"type": "disabled"}  # first words sooner
        self.last_cost = 0.0
        tokens_in = tokens_out = 0
        try:
            with httpx.stream("POST", base + "/v1/messages", headers=headers, json=body,
                              timeout=httpx.Timeout(120, connect=10)) as r:
                if r.status_code != 200:
                    msg = r.read().decode(errors="ignore")
                    if r.status_code == 400 and self._no_thinking_ok and "thinking" in msg.lower():
                        self._no_thinking_ok = False
                        yield from self.stream(system, user, max_tokens, temperature, model)
                        return
                    raise BackendError(f"Claude API error {r.status_code}: {msg[:300]}")
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:].strip() or "{}")
                    kind = ev.get("type")
                    if kind == "message_start":
                        tokens_in = ev["message"]["usage"].get("input_tokens", 0)
                    elif kind == "content_block_delta" and ev["delta"].get("type") == "text_delta":
                        yield ev["delta"]["text"]
                    elif kind == "message_delta":
                        tokens_out = ev.get("usage", {}).get("output_tokens", tokens_out)
                    elif kind == "error":
                        raise BackendError(f"Claude API error: {ev.get('error', {}).get('message', ev)}")
        except httpx.HTTPError as e:
            raise BackendError(f"could not reach the Claude API ({e})") from e
        self.last_cost = _record(tokens_in, tokens_out)


# ---------------------------------------------------------------- selection

OLLAMA = Ollama()
CLAUDE = Claude()


def query_backend():
    """The model that writes a search query from the code, or None: the search then goes by the words in the code."""
    choice = config.load()["llm"]["query_backend"]
    if choice == "auto":  # on a CPU the query would come long after the first results
        choice = "ollama" if embed.on_gpu() and time.monotonic() > OLLAMA.look_again else "none"
    return {"ollama": OLLAMA, "anthropic": CLAUDE}.get(choice)


def explain_backend() -> tuple[object | None, str | None]:
    """Returns (backend, note). note explains a fallback, if any. The backend is None for "none"."""
    choice = config.load()["llm"]["explain_backend"]
    if choice == "none":
        return None, None
    if choice == "ollama":
        return OLLAMA, None
    why = CLAUDE.why_unavailable()
    if why is None:
        return CLAUDE, None
    if choice == "anthropic":
        return OLLAMA, f"Using the local model because {why}."
    return OLLAMA, None
