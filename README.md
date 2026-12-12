# Research Library

Your own books and papers, searchable from your code editor.

Select some code, or put the cursor inside a function, and press a shortcut. The library finds the passages
in your PDFs that explain what the code does, cited with section and printed page number ("Smith, §2.1.3,
p. 87"). Link a function to the page it comes from: the reference then stands above it, for everybody who has the
code, and asks to be checked again when the function changes. With a language model the library can also explain
the code, using only those passages. Claude Code can search the same library.

It runs on any laptop. Finding passages needs no graphics card and no AI model: the small version takes about
300 MB and answers in milliseconds. The full version, for a computer with an NVIDIA graphics card, adds
equations in LaTeX and explanations written on your own computer. See [Two versions](#two-versions).

Everything runs locally: reading the PDFs, the search and the language model. Nothing leaves your computer
unless you connect Claude, which is optional.

It was built for research code in mathematics and physics, where the theory lives in books full of
equations, but nothing in it is specific to a field: you tell it what your research is about when you set
it up.

## What it does

| In VS Code | Shortcut | What you get |
|---|---|---|
| Theory for this code | Ctrl+Alt+T | The passages from your library that explain the selected code, in a panel beside it. Click a citation to see that page beside your code. |
| Explain this code with theory | Ctrl+Alt+E | The same passages, and an explanation that links each part of the code to the equations in them and points out where the code differs (a missing factor, a sign, a different condition). |
| Ask the library | Ctrl+Alt+Q | The passages that answer a question in your own words, with your selected code if there is any, and a written answer from them. |

The written parts of Explain and Ask need a language model, on your computer or Claude (see
[Written explanations](#written-explanations)). Without one, you get the passages. On a Mac the shortcuts are
Control+Option+T, E and Q.

For **Claude Code** it is an MCP server with three tools: `search_library`, `get_section` (read a whole
section) and `list_sources`. Claude is told to cite the passages it uses and to copy equations exactly.

## Saved links

Once you have found the page that a function comes from, keep it, so that nobody has to look for it again: click
**Link to ...** under the passage and choose the equation, theorem, algorithm or section. From then on the
reference stands above the function.

![A function that has changed since its link was checked, and the page it is linked to](docs/saved-links.png)

*Somebody has changed the last line of `simpson`. The page beside it says h / 3, so the change was a mistake.*

- **Click the reference** to see the page beside the code, with the equation marked. It is the printed page, so you
  can check the formula itself, not a converted text. You can turn the pages, enlarge them, and link the function
  to another one.
- **When the function changes, the link asks to be checked again.** With its page open, the new lines are marked.
  *Still right* confirms the link for the code as it is now. Comments, docstrings, blank lines and the spaces
  within a line do not count as changes.
- **The code is found again** if it stands in another place, has a new name or was moved to another file. If it is
  gone, the link says so.
- You can link a function, a class, the lines you have selected, and code in a notebook.
- **"Research Library: Show saved links"** (in the command palette, Ctrl+Shift+P) lists all links of the open
  folder, those to check again first.

The links are in `theory-links.json`, in the folder that is open in VS Code. Commit this file with your code: then
everybody who has the code has the links. Those who also have this app and the PDF see the pages, even if their
copy of the PDF is a different one, for example with a cover page. Without the app, the file still says in plain
words which function comes from which page. It holds no text of the books but the section headings. You can also
write links into it by hand, without `checked`, `starts` and `lines`: they are shown as "not checked yet".
`demo/theory-links.json` is an example.

Functions are recognised in Python, Julia, C, C++, Fortran, MATLAB, R, Rust, Go, Java, JavaScript and some more
languages. In others it takes VS Code's extension for the language, or you select the lines.

## Two versions

| | Small | Full |
|---|---|---|
| Computer | any, with Python 3.11 or newer | an NVIDIA graphics card with 8 GB of memory or more (12 GB for the suggested language model), and Python 3.11 or 3.12 |
| Disk space | about 300 MB | about 20 GB |
| Reading PDFs | PyMuPDF and this app's own rules, a few seconds for a book. Keeps headings, program listings, subscripts and powers, but equations are plain text, and parts of them can be missing or out of order: click the citation to see the page. | Marker, a few seconds a page. Equations become LaTeX and are typeset in the panel, and scanned pages are read too. |
| Finding passages | by the words in your code, its comments and its names, in about 10 ms | by words and by meaning, and once more with a search query written by the language model, in about a second |
| Written explanations | if you add a language model or Claude | from a language model on your computer |

If your graphics card can run the full version, setup asks which one you want; otherwise it installs the small
one. You can start small: `setup.bat full` (or `./setup.sh full`) later turns it into the full version and
keeps your library and settings.

The small version does not find less. In a test on the library this app was developed with (46 PDFs of
statistical physics, 1,817 pages), 67 pieces of code were looked up, each with and without its comments. The
right section was among the first five passages in 107 of these 134 searches with the small version, and in 102
with the full version's search models. It came first in 71 and in 57. That is one library in one field, so
[measure it on yours](#checking-how-well-it-works-on-your-library). What the full version adds is readable
equations, scanned pages and explanations.

## How it works

1. **Reading.** The small version takes the text that is in the PDF, with
   [PyMuPDF](https://github.com/pymupdf/PyMuPDF), and works out from positions and fonts what is a heading, a
   running head, a program listing or a subscript. The full version uses
   [Marker](https://github.com/VikParuchuri/marker), AI models that look at the page and write equations as
   LaTeX.
2. **Splitting.** The text is split at the book's own sections, so every passage knows its section number, its
   pages and the labelled items in it (Algorithm 1.1, Theorem 2.3, equation (2.14)).
3. **Searching.** The words in your code are looked up in SQLite's full-text index. Identifiers are split
   (`flip_cluster` is "flip" and "cluster"), the names of the file and its functions count double, and British
   and American spellings find each other. The full version also compares meanings (the bge-m3 embedding
   model), and a reranker (bge-reranker-v2-m3) puts the best 40 candidates in order.
4. **Writing.** A language model run by [Ollama](https://ollama.com) (qwen3.5:9b unless you choose another)
   writes the explanations. It is told to use only the passages, to cite them and to copy equations exactly. In
   the full version it also turns your code into a search query.

## What you need

- Windows 10 or 11, Linux or macOS. It was developed on Windows. The automated tests also run on Linux and
  macOS, but the app has seen little use there.
- Python 3.11 or newer (3.11 or 3.12 for the full version: Marker 1.x does not install on newer ones). If you
  have none, setup can put a private copy in the app's folder with [uv](https://docs.astral.sh/uv/).
- VS Code for the shortcuts. Claude Code is optional.

The full version also needs:

- An NVIDIA graphics card. With the suggested language model the whole app uses about 10.5 GB of its memory,
  so 12 GB or more is best. With 8 GB, choose a smaller model (see [Making it yours](#making-it-yours)).
  Apple silicon should work too, but has not been tested. Without a graphics card the models are too slow to be
  useful, and the full version works as the small one does.
- [Ollama](https://ollama.com/download), for the language model.
- About 20 GB of disk space: the Python libraries (about 5 GB with PyTorch), the search models (4.5 GB), Marker's
  models (3.3 GB) and the language model (6.6 GB for qwen3.5:9b), plus your library.

## Getting started

In the commands below, `python` means the app's own Python: `.venv\Scripts\python` on Windows and
`.venv/bin/python` on Linux and macOS, run from the app's folder.

**1. Get the code and run setup.** Clone this repository or download it as a ZIP, then in its folder run
`setup.bat` (Windows) or `./setup.sh` (Linux, macOS).

Setup makes a Python environment in `.venv` inside the folder (nothing is installed system-wide), installs the
libraries, and asks what your research is about and the language of the answers. It writes your answers to
`config.toml`, puts the extension into VS Code and checks everything. For the full version it also installs
PyTorch for your graphics card, downloads the search models and asks which language model to use. `setup.bat small`
and `setup.bat full` choose a version without the question. You can run it again at any time.

**2. Try the demo.**

    python -m rlib demo
    python -m rlib ingest

`demo` makes a short PDF of notes on numerical methods (Monte Carlo sampling, error bars, Simpson's rule,
Newton's method, the leapfrog method) in `library/inbox`, and `ingest` reads and indexes it. In the full
version, the first PDF downloads Marker's models.

**3. Press the shortcut.** Open the `demo` folder in VS Code, open `code/metropolis.py`, put the cursor inside
`metropolis` and press Ctrl+Alt+T. The extension starts the library server when VS Code starts and stops it when
VS Code closes. (In the full version the models take about 20 seconds to load.) `code/simpson.py` has
[saved links](#saved-links) already: click the line above `simpson`, then change something in the function.

If you install VS Code later, run `python -m rlib vscode` to put the extension into it. In an editor made from
VS Code, such as VSCodium or Cursor, choose Extensions, the ... menu, Install from VSIX, and the file
`vscode-extension/research-library.vsix`, which setup has made.

**4. Add your own books and papers.** Drop PDFs into `library/inbox`. While the server runs it picks them
up within 10 seconds; otherwise run `python -m rlib ingest`. You can also name files and folders:
`python -m rlib ingest path/to/book.pdf path/to/papers/`. Ingested PDFs move to `library/books` or
`library/papers`, and the converted text is kept in `library/converted`, so changing the search settings
later does not mean reading them again. With Marker a long book takes a while. You can work meanwhile.

**5. Claude Code (optional).**

    python -m rlib claude-code

adds the library to Claude Code for all your projects (or prints the command if Claude Code is not
installed). Check it with `/mcp` in Claude Code, then ask for example "search my library for the detailed
balance condition and check my sampler against it".

**To update,** close VS Code, get the new code (`git pull`, or copy the contents of a new ZIP over the folder) and
run setup again. Your settings and your library stay as they are.

## Written explanations

Explain (Ctrl+Alt+E) and Ask (Ctrl+Alt+Q) can write an answer from the passages. Choose one of these, in either
version:

- **A language model on your computer.** Install [Ollama](https://ollama.com/download), then run

      python -m rlib pull qwen3.5:9b

  The library starts Ollama when it needs it and stops it again when it exits. If you use the Ollama app, which
  runs all the time, the library uses that. It is quick on a graphics card. Without one it still works, but an
  answer takes a minute or more (80 seconds on the processor of a fast 2026 laptop) and about 7 GB of memory.
- **Claude, through Anthropic's API.** It needs no graphics card, costs money for each answer, and sends your
  code and the passages to Anthropic. Set `[llm] explain_backend = "auto"` in `config.toml` and the
  `ANTHROPIC_API_KEY` environment variable (Windows: `setx ANTHROPIC_API_KEY "your key"` in a terminal, then
  restart VS Code; Linux and macOS: `export ANTHROPIC_API_KEY=...` in your shell profile). Never put the key in
  `config.toml`. `[anthropic] monthly_cap_usd` stops using Claude when a month's spend reaches it, and
  `python -m rlib usage` shows the spend.
- **Claude Code.** If you use it, connect the library (step 5 above) and ask there.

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
- **A smaller or larger language model.** Set `[ollama] model` and download it with `python -m rlib pull`. Any
  Ollama chat model works. Smaller ones copy equations less reliably.
- **What reads the PDFs and how it searches.** `[convert] engine` and `[search] method` are `"auto"`: they use
  Marker and the search models if those are installed and there is a graphics card to run them on. You can
  choose yourself, for example `engine = "pymupdf"` for PDFs with little maths, or `method = "keywords"` to
  leave the graphics card's memory to the language model. `force_ocr = false` makes Marker faster if your PDFs
  are born-digital and their text is clean.
- **From small to full.** Run `setup.bat full` or `./setup.sh full`. New PDFs are then read by Marker. For the
  ones you already have, `python -m rlib reindex --engine marker` reads them again (a few seconds a page).
- **The panel in VS Code.** It is plain JavaScript and CSS, in `vscode-extension/`, with nothing to compile. After a
  change, run `python -m rlib vscode` and restart VS Code.
- **The PDF viewer.** "Open the PDF", above a page, opens the whole PDF with `[viewer] pdf_command`: by default
  Edge on Windows, at the same page, and your default viewer elsewhere, at the first page. Examples for SumatraPDF,
  Okular and Zathura are in `config.example.toml`.
- **Ollama.** `[ollama] url` if it runs elsewhere or on another port; `exe = ""` if you always start it
  yourself; `search_folders` to reuse a portable Ollama and its downloaded models from another app's
  folder (they are only read, never changed).

## Checking how well it works on your library

Write down pieces of your code and the place in your library that explains each, and the evaluation tells
you how often search finds it:

1. Copy `tests/retrieval.example.jsonl` to `tests/retrieval.jsonl` and `tests/explain.example.jsonl` to
   `tests/explain.jsonl`, and replace the examples with your own (git ignores both copies: they name your
   code and your books).
2. In the full version, stop the server (`stop.bat` or `./stop.sh`, or close VS Code): the evaluation loads its
   own copy of the models.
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
    python -m rlib reindex [ID]          index the converted text again, after changing the chunk size or search model
                           [--engine marker]    read the PDFs again with Marker (full version)
    python -m rlib compare PDF           Marker and PyMuPDF output side by side, to choose a converter
    python -m rlib search "query"
    python -m rlib prompts               copy the prompts for editing
    python -m rlib pull MODEL            download an Ollama model
    python -m rlib vscode                put the extension into VS Code (setup does this)
    python -m rlib claude-code           add the library to Claude Code
    python -m rlib usage                 Claude spend by month
    python -m rlib serve                 run the server (VS Code does this for you)
    python -m rlib stop                  stop the server
    python -m rlib doctor                check everything

On Windows, `start.bat`, `stop.bat`, `doctor.bat` and `ingest.bat` (drop PDFs on it) do the common ones
with a double-click; on Linux and macOS there are `start.sh` and `stop.sh`.

## Problems

- Run `python -m rlib doctor`. It shows which version you have, the settings file, how PDFs are read and
  searched, Ollama, the server and the library.
- The shortcuts do nothing in VS Code: run `python -m rlib vscode` and restart VS Code.
- There is nothing above a function that you have linked: VS Code's setting `editor.codeLens` is off.
- "theory-links.json is not valid JSON": often two people have added links, and git has left its conflict marks in
  the file. Keep the links of both between the brackets, with commas between them. The app does not change the file
  until it can read it again.
- The server's log is `library/server.log` (in VS Code: "Research Library: Show server log").
- A PDF that could not be read goes to `library/failed`, with a text file beside it that says why. On Windows, one
  that another program has open stays in `library/inbox` until you close it there.
- "No text in this PDF: its pages are pictures": the small version needs text in the PDF. Add it with a program
  such as [OCRmyPDF](https://ocrmypdf.readthedocs.io) (`ocrmypdf in.pdf out.pdf`), or use the full version.
- "Ollama stopped at once ... Is another program using port 11434?": a program other than Ollama is using
  Ollama's port. Choose another port in `[ollama] url`, for example `http://127.0.0.1:11500`.
- Out of GPU memory: set `[search] method = "keywords"`, so that the search models are not loaded, choose a
  smaller language model, or lower `[ollama] num_ctx`.

## Privacy and copyright

- The server listens on 127.0.0.1 only. The small version uses the network during setup, to download Python
  packages from PyPI. The full version also downloads PyTorch and models (from Hugging Face, Datalab and
  Ollama). After that it works without internet.
- Claude is the exception, if you connect it. With an API key, your code and the passages go to Anthropic
  when you use Explain or Ask. In Claude Code, the passages it looks up become part of your conversation.
- `theory-links.json` is meant to be shared. It names the books and papers behind your code, and has the first line
  of each linked piece of code and short hashes of its lines, to notice changes.
- Your library holds other people's copyrighted books and papers, and the index and converted text are
  copies of them. Keep them to yourself. `.gitignore` keeps `config.toml`, `library/`, `prompts/`, your
  test sets and the test reports out of git; check before you push a fork anyway.

## Licence

GPL-3.0-or-later, see [LICENSE](LICENSE). The app imports PyMuPDF (AGPL-3.0) and, in the full version, Marker
(GPL-3.0-or-later), so its own licence has to be compatible with theirs. The models of the full version have
their own licences: Marker's model weights in particular are free for research, personal use and organisations
below a revenue and funding limit, and others need a licence from Datalab. [THIRD_PARTY.md](THIRD_PARTY.md)
lists every component with its licence.

## Folders

    rlib/                 the app (Python)
    vscode-extension/     the VS Code extension
    demo/                 sample notes, programs with saved links, and test sets
    docs/                 the picture above
    tests/                automated tests, and examples of evaluation sets
    config.example.toml   every setting with its default
    library/              your PDFs, their converted text and the index (made on first use; git ignores it)
