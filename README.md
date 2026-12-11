# Research Library

Your own books and papers, searchable from your code editor.

Select some code, or put the cursor inside a function, and press a shortcut. The library finds the passages
in your PDFs that explain what the code does, cited with section and printed page number ("Smith, §2.1.3,
p. 87"), and a language model running on your computer can explain the code using only those passages.
Claude Code can search the same library.

Everything runs locally: PDF conversion, search and the language model. Nothing leaves your computer unless
you turn on the optional Claude backend.

It was built for research code in mathematics and physics, where the theory lives in books full of
equations, but nothing in it is specific to a field: you tell it what your research is about when you set
it up.

## What it does

| In VS Code | Shortcut | What you get |
|---|---|---|
| Theory for this code | Ctrl+Alt+T | The passages from your library that explain the selected code, in a panel beside it. Click a citation to open the PDF at that page. |
| Explain this code with theory | Ctrl+Alt+E | The same passages, and an explanation that links each part of the code to the equations in them and points out where the code differs (a missing factor, a sign, a different condition). |
| Ask the library | Ctrl+Alt+Q | An answer to a question in your own words, from your library, with your selected code if there is any. |

On a Mac the shortcuts are Control+Option+T, E and Q.

For **Claude Code** it is an MCP server with three tools: `search_library`, `get_section` (read a whole
section) and `list_sources`. Claude is told to cite the passages it uses and to copy equations exactly.

## How it works

1. PDFs you drop into `library/inbox` are converted to Markdown by [Marker](https://github.com/VikParuchuri/marker),
   which writes equations as LaTeX. PyMuPDF is a faster choice that reads the PDF's own text layer, but
   equations come out as plain text.
2. The text is split at the book's own sections, so every passage knows its section number, its pages and
   the labelled items in it (Algorithm 1.1, Theorem 2.3, equation (2.14)).
3. Passages are indexed twice: by keyword (SQLite full-text search) and by meaning (the bge-m3 embedding
   model). A search combines both, and a reranker (bge-reranker-v2-m3) puts the best 40 candidates in order.
4. A local model run by [Ollama](https://ollama.com) (qwen3.5:9b unless you choose another) turns your code
   into a search query and writes the explanations. It is told to use only the passages and to copy
   equations exactly, and the explanation cites the passages it uses.

## What you need

- Windows 10 or 11, Linux or macOS. It was developed on Windows with an NVIDIA GPU; Linux and macOS support
  is newer and has seen less use.
- Python 3.11 or 3.12. Marker 1.x does not install on Python 3.13 or newer. If you have neither, setup can
  put a private copy in the app's folder with [uv](https://docs.astral.sh/uv/).
- [Ollama](https://ollama.com/download), for the language model.
- An NVIDIA GPU with 12 GB of memory or more is best: with the default model the whole app uses about
  10.5 GB. It also runs on Apple silicon or on the CPU alone, but converting PDFs and writing answers are
  much slower there. With a smaller GPU, choose a smaller model (see [Making it yours](#making-it-yours)).
- About 20 GB of disk space: the Python libraries (about 5 GB with PyTorch for NVIDIA GPUs), the search
  models (4.5 GB), Marker's models (3.3 GB) and the language model (6.6 GB for qwen3.5:9b), plus your
  library.
- VS Code for the shortcuts, and Node.js once, to build the extension. Claude Code is optional.

## Getting started

In the commands below, `python` means the app's own Python: `.venv\Scripts\python` on Windows and
`.venv/bin/python` on Linux and macOS, run from the app's folder.

**1. Get the code and run setup.** Clone this repository or download it as a ZIP, then in its folder run
`setup.bat` (Windows) or `./setup.sh` (Linux, macOS).

Setup makes a Python environment in `.venv` inside the folder (nothing is installed system-wide), installs
PyTorch for your hardware and the libraries, and asks three questions: what your research is about, the
language of the answers, and which model to use. It writes your answers to `config.toml`, downloads the
search models and checks everything. You can run it again at any time.

**2. Get the language model.** Install Ollama, then run

    python -m rlib pull qwen3.5:9b

The library starts Ollama when it needs it, if Ollama is not running already, and stops it again when it
exits. If you use the Ollama app, which runs all the time, the library uses that.

**3. Try the demo.**

    python -m rlib demo
    python -m rlib ingest

`demo` makes a short PDF of notes on numerical methods (Monte Carlo sampling, error bars, Simpson's rule,
Newton's method, the leapfrog method) in `library/inbox`, and `ingest` converts and indexes it. The first
conversion with Marker downloads Marker's models.

**4. Install the VS Code extension.** Build it once (this needs [Node.js](https://nodejs.org)):

    cd vscode-extension
    npm install
    npx @vscode/vsce package --allow-missing-repository -o ../dist/
    code --install-extension ../dist/research-library-0.1.0.vsix

Later runs of setup install it from `dist/` by themselves. Now open the `demo` folder in VS Code, open
`code/metropolis.py`, put the cursor inside `metropolis` and press Ctrl+Alt+T. The first time, the
extension asks for the folder you installed the Research Library in. From then on it starts the library
server when VS Code starts (loading the models takes about 20 seconds) and stops it when VS Code closes.

**5. Add your own books and papers.** Drop PDFs into `library/inbox`. While the server runs it picks them
up within 10 seconds; otherwise run `python -m rlib ingest`. You can also name files and folders:
`python -m rlib ingest path/to/book.pdf path/to/papers/`. Ingested PDFs move to `library/books` or
`library/papers`, and the converted text is kept in `library/converted`, so changing the search settings
later does not mean converting again. Marker with OCR on every page takes a few seconds per page on a GPU,
so a long book takes a while. You can work meanwhile.

**6. Claude Code (optional).**

    python -m rlib claude-code

adds the library to Claude Code for all your projects (or prints the command if Claude Code is not
installed). Check it with `/mcp` in Claude Code, then ask for example "search my library for the detailed
balance condition and check my sampler against it".

## Making it yours

Your settings are in `config.toml`, which git ignores. `config.example.toml` lists every setting with an
explanation; a setting you leave out of `config.toml` takes its value from there. Restart the server after
a change (in VS Code: "Research Library: Restart server").

- **Your field and language.** `[profile] field` goes into the prompts ("You read code from a research
  project in ..."), `language` sets the language and spelling of the answers, and `subjects` tells Claude
  Code what your library covers.
- **The prompts.** `python -m rlib prompts` copies the three prompts (query writer, explainer, question
  answerer) into `prompts/`. Edit them there: they are read on every request, and `{field}` and
  `{language}` are filled in from `config.toml`. Delete a file to go back to the default.
- **Names and page numbers in citations.** The app guesses a short name for each source (the first
  author's surname, or the title up to a colon) and how PDF pages map to printed pages (from the PDF's page
  labels). Correct them in `library/sources.toml`: `python -m rlib sources` creates it with instructions,
  and one entry can cover a whole folder of chapter files. Or fix one source at a time:
  `python -m rlib edit 3 --short Smith --pdf-page 100 --printed-page 88` (`python -m rlib list` shows the
  ids).
- **A smaller or larger model.** Set `[ollama] model` and download it with `python -m rlib pull`. Any
  Ollama chat model works. Smaller ones copy equations less reliably.
- **The converter.** `[convert] engine = "pymupdf"` for PDFs with little maths, or without a GPU.
  `force_ocr = false` if your PDFs are born-digital and their text layer is clean.
- **The PDF viewer.** `[viewer] pdf_command`: by default Edge on Windows, which opens the PDF at the cited
  page, and your default viewer elsewhere. Examples for SumatraPDF, Okular and Zathura are in
  `config.example.toml`.
- **Ollama.** `[ollama] url` if it runs elsewhere or on another port; `exe = ""` if you always start it
  yourself; `search_folders` to reuse a portable Ollama and its downloaded models from another app's
  folder (they are only read, never changed).
- **Claude for explanations (optional).** Search queries always come from the local model, but Explain and
  Ask can use Claude: set `[llm] explain_backend = "auto"` and the `ANTHROPIC_API_KEY` environment variable
  (Windows: `setx ANTHROPIC_API_KEY "your key"` in a terminal, then restart VS Code; Linux and macOS:
  `export ANTHROPIC_API_KEY=...` in your shell profile). Never put the key in `config.toml`. Your code and
  the passages are then sent to Anthropic. `[anthropic] monthly_cap_usd` switches back to the local model
  when a month's spend reaches it, and `python -m rlib usage` shows the spend.

## Checking how well it works on your library

Write down pieces of your code and the place in your library that explains each, and the evaluation tells
you how often search finds it:

1. Copy `tests/retrieval.example.jsonl` to `tests/retrieval.jsonl` and `tests/explain.example.jsonl` to
   `tests/explain.jsonl`, and replace the examples with your own (git ignores both copies: they name your
   code and your books).
2. Stop the server (`stop.bat` or `./stop.sh`, or close VS Code): the evaluation loads its own copy of the
   models.
3. Run `python -m rlib.evaluate retrieval` for recall@1, recall@5 and timings, and
   `python -m rlib.evaluate explain` for the answers, with any equation that is not in the passages
   flagged. Reports go to `tests/reports/`.

The demo has its own set: `python -m rlib.evaluate retrieval --file demo/retrieval.jsonl`.

## Commands

    python -m rlib init                  make config.toml (setup runs this)
    python -m rlib demo                  put the sample PDF in the inbox
    python -m rlib ingest [PDFs or folders]
    python -m rlib list                  sources with their ids
    python -m rlib edit ID [--short ..] [--title ..] [--authors ..] [--year ..] [--kind book|paper]
                           [--pdf-page N --printed-page M]
    python -m rlib sources               apply library/sources.toml
    python -m rlib remove ID             remove from the index (the PDF stays)
    python -m rlib reindex [ID]          re-chunk and re-embed, after changing the embedding model or chunk size
    python -m rlib compare PDF           Marker and PyMuPDF output side by side, to choose a converter
    python -m rlib search "query"
    python -m rlib prompts               copy the prompts for editing
    python -m rlib pull MODEL            download an Ollama model
    python -m rlib claude-code           add the library to Claude Code
    python -m rlib usage                 Claude spend by month
    python -m rlib serve                 run the server (VS Code does this for you)
    python -m rlib doctor                check everything

On Windows, `start.bat`, `stop.bat`, `doctor.bat` and `ingest.bat` (drop PDFs on it) do the common ones
with a double-click; on Linux and macOS there are `start.sh` and `stop.sh`.

## Problems

- Run `python -m rlib doctor`. It shows the settings file, GPU, Ollama, models, server and library.
- The server's log is `library/server.log` (in VS Code: "Research Library: Show server log").
- "Ollama stopped at once ... Is another program using port 11434?": a program other than Ollama is using
  Ollama's port. Choose another port in `[ollama] url`, for example `http://127.0.0.1:11500`.
- Out of GPU memory: choose a smaller model, lower `[ollama] num_ctx`, set `[embed] reranker = ""`, or run
  the search models on the CPU with `[embed] device = "cpu"`.

## Privacy and copyright

- The server listens on 127.0.0.1 only. The network is used to download packages and models (PyPI,
  PyTorch, Hugging Face, Datalab for Marker's models, and Ollama), and for Claude only if you turn it on.
- Your library holds other people's copyrighted books and papers, and the index and converted text are
  copies of them. Keep them to yourself. `.gitignore` keeps `config.toml`, `library/`, `prompts/`, your
  test sets and the test reports out of git; check before you push a fork anyway.

## Licence

GPL-3.0-or-later, see [LICENSE](LICENSE). The app imports Marker (GPL-3.0-or-later) and PyMuPDF
(AGPL-3.0), so its own licence has to be compatible with theirs. The models have their own licences:
Marker's model weights in particular are free for research, personal use and organisations below a
revenue and funding limit, and others need a licence from Datalab. [THIRD_PARTY.md](THIRD_PARTY.md) lists
every component with its licence.

## Folders

    rlib/                 the app (Python)
    vscode-extension/     the VS Code extension
    demo/                 sample notes, programs and test sets
    tests/                automated tests, and examples of evaluation sets
    config.example.toml   every setting with its default
    library/              your PDFs, their converted text and the index (made on first use; git ignores it)
