"""Local embedding model and reranker (sentence-transformers). Optional: the small install leaves them out, and
without a graphics card they are too slow to be worth it (see search.method)."""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from . import config

log = logging.getLogger("rlib.embed")
# Held while the AI libraries are imported and while a model loads, here and in convert.py. While transformers loads
# a model, it replaces functions of PyTorch for the whole program: a model that another thread loads at that moment
# comes out without its weights.
LOADING = threading.RLock()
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


def installed() -> bool:
    """Whether the full version's libraries are there. The small install has neither PyTorch nor the models."""
    return find_spec("torch") is not None and find_spec("sentence_transformers") is not None


def on_gpu() -> bool:
    return installed() and device() != "cpu"


@lru_cache(maxsize=1)
def device() -> str:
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


def _load(cls, name: str, first_file: str, **kw):
    """The model from the folder it was downloaded to before, else by name from Hugging Face. Loading by name asks
    huggingface.co about a model that is already here too, and without internet that takes minutes and then fails."""
    from huggingface_hub import snapshot_download

    try:
        folder = Path(snapshot_download(name, local_files_only=True))  # only looks, and may find half a download
        if (folder / first_file).exists():
            return cls(str(folder), **kw)
    except RuntimeError:  # the model is here but does not load, for example because the graphics memory is full
        raise
    except Exception as e:  # OSError, ValueError or TypeError, depending on the file that is missing
        log.info("%s is not (completely) on this computer: %s", name, type(e).__name__)
    return cls(name, **kw)


def embedder():
    global _embedder
    if _embedder is None:  # asked before LOADING is taken too, so that no search waits while Marker loads
        with LOADING:
            if _embedder is None:
                _embedder = _load_embedder(config.load()["embed"])
    return _embedder


def _load_embedder(cfg: dict):
    if cfg["model"] == "hash":
        return _HashEmbedder()
    from sentence_transformers import SentenceTransformer

    dev = device()
    m = _load(SentenceTransformer, cfg["model"], "modules.json", device=dev, model_kwargs=_fp16_kwargs(dev))
    if dev == "cuda":
        m = m.half()
    m.max_seq_length = 1024
    _release_cache(dev)
    return m


def reranker():
    global _reranker
    cfg = config.load()["embed"]
    if not cfg.get("reranker"):
        return None
    if _reranker is None:
        with LOADING:
            if _reranker is None:
                _reranker = _load_reranker(cfg)
    return _reranker


def _load_reranker(cfg: dict):
    from sentence_transformers import CrossEncoder

    dev = device()
    m = _load(CrossEncoder, cfg["reranker"], "config.json", device=dev, max_length=512, model_kwargs=_fp16_kwargs(dev))
    if dev == "cuda":
        m.model.half()
    _release_cache(dev)
    return m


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
