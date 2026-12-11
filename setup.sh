#!/usr/bin/env bash
# One-time setup on Linux or macOS: Python environment, PyTorch, libraries, your settings, search models.
# Safe to run again: it skips what is already done, and model downloads resume where they stopped.
set -euo pipefail
cd "$(dirname "$0")"

make_venv() {
  local py=""
  # marker-pdf 1.x needs Pillow 10, which has no wheels for Python 3.13 or newer, so use 3.12 or 3.11.
  for v in python3.12 python3.11; do
    if command -v "$v" >/dev/null 2>&1; then py="$v"; break; fi
  done
  if [ -z "$py" ] && command -v uv >/dev/null 2>&1; then
    echo "Installing a private Python 3.12 into .python (nothing outside this folder) ..."
    uv python install 3.12 --install-dir "$PWD/.python" --no-bin
    py="$(ls -d "$PWD"/.python/cpython-3.12.*/bin/python3.12 2>/dev/null | head -n 1 || true)"
  fi
  if [ -z "$py" ]; then
    echo "Python 3.11 or 3.12 is needed: marker-pdf 1.x does not install on 3.13 or newer." >&2
    echo "Install Python 3.12 (or uv) and run setup again." >&2
    exit 1
  fi
  echo "Creating .venv with $py ..."
  "$py" -m venv .venv
}

[ -d .venv ] || make_venv
PY="$PWD/.venv/bin/python"
"$PY" -m pip install --upgrade pip

TORCH_INDEX=""
if [ "$(uname)" = "Darwin" ]; then
  echo "macOS: installing PyTorch (it uses the Apple GPU where it can) ..."
  "$PY" -m pip install torch
elif command -v nvidia-smi >/dev/null 2>&1; then
  echo "NVIDIA GPU found: installing PyTorch for CUDA 12.8 ..."
  TORCH_INDEX="https://download.pytorch.org/whl/cu128"
  "$PY" -m pip install torch --index-url "$TORCH_INDEX"
else
  echo "No NVIDIA GPU found: installing PyTorch for the CPU. Converting PDFs and writing answers will be slow."
  "$PY" -m pip install torch --index-url "https://download.pytorch.org/whl/cpu"
fi

echo "Installing libraries ..."
"$PY" -m pip install -r requirements.txt

# Another package can swap in a different PyTorch build from PyPI. Put the CUDA build back if so.
if [ -n "$TORCH_INDEX" ] && ! "$PY" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"; then
  echo "Restoring the CUDA build of PyTorch ..."
  "$PY" -m pip install --force-reinstall --no-deps torch --index-url "$TORCH_INDEX"
fi

[ -f config.toml ] || "$PY" -m rlib init

echo "Downloading the embedding model and reranker (first run only, about 4.5 GB) ..."
"$PY" -c "from rlib import embed; embed.warm(); print('models ready')"

vsix="$(ls dist/*.vsix 2>/dev/null | head -n 1 || true)"
if [ -n "$vsix" ] && command -v code >/dev/null 2>&1; then
  code --install-extension "$vsix" --force
else
  echo 'VS Code extension: see step 4 of "Getting started" in README.md to build and install it.'
fi

"$PY" -m rlib doctor
echo
echo "Setup finished. Next: .venv/bin/python -m rlib demo   (or put your PDFs in library/inbox)"
echo "then .venv/bin/python -m rlib ingest, and open VS Code."
