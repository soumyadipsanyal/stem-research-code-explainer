#!/usr/bin/env bash
# One-time setup on Linux or macOS. There are two versions (README.md, "Two versions"):
#   ./setup.sh small   any computer, about 300 MB
#   ./setup.sh full    also Marker and the search models, for an NVIDIA graphics card, about 20 GB
#   ./setup.sh         asks if there is a suitable graphics card, otherwise installs the small version
# Safe to run again: it skips what is already done, and model downloads resume where they stopped. Running it with
# "full" turns a small version into a full one and keeps your library and settings.
set -euo pipefail
cd "$(dirname "$0")"

kind="${1:-}"
case "$kind" in
  small|full) ;;
  "")
    kind=small
    # A card with 8 GB reports a little less.
    gpu_mb="$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | grep -E '^[0-9]+$' | sort -n | tail -n 1 || true)"
    if [ "${gpu_mb:-0}" -ge 7500 ]; then
      echo "This computer has a graphics card that can run the full version: equations as LaTeX, search by meaning, and a"
      echo "language model on your computer that explains the code. It takes about 20 GB of disk space, the small version"
      echo '300 MB. You can start small and run "./setup.sh full" later.'
      read -r -p "Install the full version? [Y/n] " answer || answer=""
      case "$answer" in [nN]*) ;; *) kind=full ;; esac
    else
      echo "Installing the small version. The full one needs an NVIDIA graphics card with 8 GB of memory or more."
      if [ "$(uname)" = "Darwin" ]; then echo 'On a Mac with an Apple chip you can also try "./setup.sh full".'; fi
    fi ;;
  *) echo "Use: ./setup.sh, ./setup.sh small or ./setup.sh full" >&2; exit 1 ;;
esac

make_venv() {
  local py=""
  # marker-pdf 1.x, in the full version, needs Pillow 10, which has no wheels for Python 3.13 or newer. So 3.12 or 3.11
  # come first, and a newer one only for the small version.
  for v in python3.12 python3.11; do
    if command -v "$v" >/dev/null 2>&1; then py="$v"; break; fi
  done
  if [ -z "$py" ] && [ "$kind" = small ]; then
    for v in python3 python; do
      if "$v" -c "import sys; sys.exit(sys.version_info < (3, 11))" >/dev/null 2>&1; then py="$v"; break; fi
    done
  fi
  if [ -z "$py" ] && command -v uv >/dev/null 2>&1; then
    echo "Installing a private Python 3.12 into .python (nothing outside this folder) ..."
    uv python install 3.12 --install-dir "$PWD/.python" --no-bin
    py="$(ls -d "$PWD"/.python/cpython-3.12.*/bin/python3.12 2>/dev/null | head -n 1 || true)"
  fi
  if [ -z "$py" ]; then
    echo "Python is needed: 3.12 works for both versions. Install it (or uv) and run setup again." >&2
    exit 1
  fi
  echo "Creating .venv with $py ..."
  "$py" -m venv .venv
}

[ -d .venv ] || make_venv
PY="$PWD/.venv/bin/python"
if [ "$kind" = full ] && ! "$PY" -c "import sys; sys.exit(sys.version_info >= (3, 13))"; then
  echo "The full version needs Python 3.11 or 3.12, and the .venv folder here was made with a newer one." >&2
  echo 'Delete the .venv folder and run "./setup.sh full" again. Your library and settings are not in it.' >&2
  exit 1
fi
"$PY" -m pip install --upgrade pip

if [ "$kind" = full ]; then
  TORCH_INDEX=""
  if [ "$(uname)" = "Darwin" ]; then
    echo "macOS: installing PyTorch (it uses the Apple GPU where it can) ..."
    "$PY" -m pip install torch
  elif command -v nvidia-smi >/dev/null 2>&1; then
    echo "NVIDIA GPU found: installing PyTorch for CUDA 12.8 ..."
    TORCH_INDEX="https://download.pytorch.org/whl/cu128"
    "$PY" -m pip install torch --index-url "$TORCH_INDEX"
  else
    echo "No NVIDIA GPU found: installing PyTorch for the CPU. The app will search by keywords and read PDFs with PyMuPDF,"
    echo "as the small version does, because the models are too slow on a CPU."
    "$PY" -m pip install torch --index-url "https://download.pytorch.org/whl/cpu"
  fi
  echo "Installing libraries ..."
  "$PY" -m pip install -r requirements-full.txt
  # Another package can swap in a different PyTorch build from PyPI. Put the CUDA build back if so.
  if [ -n "$TORCH_INDEX" ] && ! "$PY" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"; then
    echo "Restoring the CUDA build of PyTorch ..."
    "$PY" -m pip install --force-reinstall --no-deps torch --index-url "$TORCH_INDEX"
  fi
else
  echo "Installing libraries ..."
  "$PY" -m pip install -r requirements.txt
fi

[ -f config.toml ] || "$PY" -m rlib init

if [ "$kind" = full ]; then
  echo "Getting the search models ready. The first time this downloads about 4.5 GB ..."
  "$PY" -c "from rlib import embed, search; search.method() == 'models' and embed.warm(); print('done')"
fi

vsix="$(ls vscode-extension/*.vsix 2>/dev/null | tail -n 1 || true)"
if [ -n "$vsix" ] && command -v code >/dev/null 2>&1; then
  code --install-extension "$vsix" --force
else
  echo 'VS Code extension: see "Getting started" in README.md to build and install it.'
fi

"$PY" -m rlib doctor
echo
echo "Setup finished. Next: .venv/bin/python -m rlib demo   (or put your PDFs in library/inbox)"
echo "then .venv/bin/python -m rlib ingest, and open VS Code."
