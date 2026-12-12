# Third-party software and models

Research Library is licensed under the GNU General Public License, version 3 or later (see LICENSE). It
imports PyMuPDF, which is AGPL-3.0 (or commercial), and in the full version Marker, which is GPL-3.0-or-later,
so its own licence has to be compatible with both.

Only the VS Code extension's two libraries are included in this repository. Setup downloads the rest from its
usual sources, and each part comes with its own licence. The licences below were read from the installed
packages and the models' cards. Versions change, so check the current terms if they matter to you, for
example for commercial use.

## Python packages

Both versions:

| Package | Used for | Licence |
|---|---|---|
| PyMuPDF | reading PDFs, the demo PDF | GNU AGPL-3.0, or a commercial licence from Artifex |
| NumPy | vectors | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0 |
| FastAPI | the local HTTP server | MIT |
| uvicorn | runs the server | BSD-3-Clause |
| httpx | HTTP client | BSD-3-Clause |
| mcp | the MCP server for Claude Code | MIT |

The full version also installs:

| Package | Used for | Licence |
|---|---|---|
| marker-pdf (1.x) | PDF to Markdown, with equations as LaTeX | GPL-3.0-or-later |
| surya-ocr | layout and OCR models' code, used by Marker | GPL-3.0-or-later |
| pypdfium2 | PDF rendering, used by Marker | (Apache-2.0 or BSD-3-Clause) and PDFium's third-party licences |
| pdftext | PDF text, used by Marker | Apache-2.0 |
| PyTorch | runs the models | BSD-3-Clause |
| sentence-transformers, transformers | the embedding model and the reranker | Apache-2.0 |
| hf-xet | faster downloads from Hugging Face | Apache-2.0 |
| six | needed by Marker's Markdown renderer | MIT |

Checked with marker-pdf 1.10.2, surya-ocr 0.17.1 and PyMuPDF 2.2. PyMuPDF 2.2 also installs two
companion packages from Artifex, pymupdf-layout and pymupdf4llm, which carry no licence information in
their package files. This app does not use them directly.

## Models

The small version uses none of these, unless you add a language model.

| Model | Used for | Licence | Downloaded from, size |
|---|---|---|---|
| BAAI/bge-m3 | embeddings: search by meaning | MIT | Hugging Face, about 2.3 GB |
| BAAI/bge-reranker-v2-m3 | putting search results in order | Apache-2.0 | Hugging Face, about 2.3 GB |
| Marker's models (layout, text detection, text recognition, tables, OCR error detection) | converting PDFs | a modified AI Pubs Open RAIL-M licence: free for research, personal use, and startups under $2M in funding or revenue. For other commercial use see Datalab's pricing page. | Datalab, about 3.3 GB, at the first conversion |
| qwen3.5:9b (the default; you can choose another) | search queries and explanations | Apache-2.0 | Ollama's library, about 6.6 GB |

If you choose another Ollama model, its own licence applies.

## VS Code extension

| Package | Used for | Licence |
|---|---|---|
| KaTeX 0.19.1 | showing equations in the panel | MIT, its fonts SIL Open Font License 1.1 |
| marked 18.3.0 | showing Markdown in the panel | MIT |

The files that the panel needs are in `vscode-extension/lib`, as they are in the npm packages `katex` and `marked`,
with their licences beside them. To update one, copy the same files from its newer package.

## Programs you install yourself

- Ollama (MIT) runs the language model.
- VS Code and Claude Code come with their own terms.
- If you turn on Claude for explanations, your code and passages from your library are sent to Anthropic
  under Anthropic's terms.
