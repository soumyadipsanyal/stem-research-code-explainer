"""Shared set-up for the tests: settings and a library in a temporary folder, with stand-ins that need no
GPU, no model downloads and no Ollama (the "hash" embedder, no reranker, the PyMuPDF converter).

Every test file imports this before anything from rlib, because it points RLIB_CONFIG at the test settings.
Run the tests from the app's folder:  python -m unittest discover -s tests -v
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Resolved, as rlib resolves the settings path: on macOS /var is a link to /private/var, and Windows may
# give the temporary folder a short name (RUNNER~1).
TMP = Path(tempfile.mkdtemp(prefix="rlib-test-")).resolve()
CONFIG = TMP / "config.toml"
CONFIG.write_text("""
[profile]
field = "numerical analysis"
language = "British English"

[server]
watch_inbox = false

[convert]
engine = "pymupdf"

[embed]
model = "hash"
reranker = ""
device = "cpu"

[ollama]
url = "http://127.0.0.1:9"    # nothing listens there
exe = ""                      # and nothing is started
""", encoding="utf-8")
os.environ["RLIB_CONFIG"] = str(CONFIG)
os.environ.pop("ANTHROPIC_API_KEY", None)
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
