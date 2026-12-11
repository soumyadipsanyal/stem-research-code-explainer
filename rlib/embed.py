"""Local embedding model and reranker (sentence-transformers; on the GPU when there is one)."""
from __future__ import annotations

import hashlib
import re
import threading
from functools import lru_cache

import numpy as np

from . import config

_lock = threading.Lock()
_embedder = None
_reranker = None


class _HashEmbedder:
    """Test-only stand-in (model = "hash"): bag of hashed words. No download, no GPU."""

    dim = 512

    def encode(self, texts, **_):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in re.findall(r"[a-z]{3,}", t.lower()):
                out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norms, 1e-9)


@lru_cache(maxsize=1)
def _device() -> str:
    """[embed] device; "auto" picks an NVIDIA GPU, then an Apple GPU, then the CPU."""
    wanted = config.load()["embed"].get("device", "auto")
    if wanted != "auto":
        return wanted
    import torch

    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    return "mps" if mps is not None and mps.is_available() else "cpu"


def _fp16_kwargs(device: str) -> dict:
    """Load weights as fp16 directly on the GPU. Loading fp32 and calling .half() afterwards left
    about 2 GB of freed fp32 memory reserved by PyTorch's allocator (4.35 GB reserved for 2.3 GB of weights)."""
    if device != "cuda":
        return {}
    import torch

    return {"torch_dtype": torch.float16}


def _release_cache(device: str) -> None:
    if device == "cuda":
        import torch

        torch.cuda.empty_cache()


def embedder():
    global _embedder
    with _lock:
        if _embedder is None:
            cfg = config.load()["embed"]
            if cfg["model"] == "hash":
                _embedder = _HashEmbedder()
            else:
                from sentence_transformers import SentenceTransformer

                device = _device()
                m = SentenceTransformer(cfg["model"], device=device, model_kwargs=_fp16_kwargs(device))
                if device == "cuda":
                    m = m.half()
                m.max_seq_length = 1024
                _embedder = m
                _release_cache(device)
        return _embedder


def reranker():
    global _reranker
    with _lock:
        cfg = config.load()["embed"]
        if not cfg.get("reranker"):
            return None
        if _reranker is None:
            from sentence_transformers import CrossEncoder

            device = _device()
            r = CrossEncoder(cfg["reranker"], device=device, max_length=512, model_kwargs=_fp16_kwargs(device))
            if device == "cuda":
                r.model.half()
            _reranker = r
            _release_cache(device)
        return _reranker


def encode(texts: list[str]) -> np.ndarray:
    cfg = config.load()["embed"]
    vecs = embedder().encode(texts, batch_size=cfg["batch_size"], normalize_embeddings=True,
                             convert_to_numpy=True, show_progress_bar=False)
    return np.asarray(vecs, dtype=np.float32)


def rerank(query: str, texts: list[str]) -> np.ndarray | None:
    r = reranker()
    if r is None or not texts:
        return None
    pairs = [(query, t[:2000]) for t in texts]
    return np.asarray(r.predict(pairs, batch_size=16, show_progress_bar=False), dtype=np.float32)


def warm() -> None:
    encode(["warm up"])
    rerank("warm up", ["warm up"])
