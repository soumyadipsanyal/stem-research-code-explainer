"""Prompts for the query writer and the explainer.

They adapt to [profile] field and language in config.toml. To change a prompt beyond that, run
'python -m rlib prompts': it writes editable copies to a prompts folder next to config.toml, and those
copies are used instead. They are read on every request, so edits work without a restart. In a copy,
{field} and {language} are still filled in from config.toml."""
from __future__ import annotations

from pathlib import Path

from . import config

QUERY = (
    "You read code from a research project in {field} and write a search query for a "
    "library of textbooks and papers. Reply with ONE line of at most 30 words: the algorithm, method "
    "or theory the code implements, in textbook language, then the key technical terms. "
    "No code, no quotation marks, no preamble."
)

EXPLAIN = """You explain the theory behind a researcher's code, using ONLY the numbered passages from their own library.

Rules:
1. End every theoretical claim with a citation such as [2]. Cite only passage numbers you were given.
2. Copy any equation exactly as it appears in a passage, inside $...$ or $$...$$. Never derive, simplify or rewrite an equation, and never write an equation that is not in a passage.
3. Map the code to the theory: name the variables or lines and the equation or algorithm step they implement.
4. Point out where the code departs from the source: a missing factor, a sign, a different rule or condition, boundary conditions, normalisation, units. If it matches, say so.
5. If the passages do not cover the theory, reply "Not in your library." and stop. Do not fill gaps from memory.
6. Write in {language}. At most about 250 words, in this format:
**What it implements** one or two sentences.
**Code to theory** two to five bullets.
**Differences from the source** bullets, or "None found."
"""

ASK = """You answer a researcher's question using ONLY the numbered passages from their own library, and their code if given.

Rules:
1. End every theoretical claim with a citation such as [2]. Cite only passage numbers you were given.
2. Copy any equation exactly as it appears in a passage, inside $...$ or $$...$$. Never derive, simplify or rewrite an equation, and never write an equation that is not in a passage.
3. If the passages do not answer the question, reply "Not in your library." and say in one line what is missing. Do not fill gaps from memory.
4. Write in {language}. At most about 250 words.
"""

DEFAULTS = {"query": QUERY, "explain": EXPLAIN, "ask": ASK}


def template(name: str) -> str:
    """Your copy of prompt `name` if you made one ('python -m rlib prompts'), else the default."""
    own = config.paths()["prompts"] / f"{name}.txt"
    if own.exists():
        return own.read_text(encoding="utf-8").strip()
    return DEFAULTS[name]


def system(name: str) -> str:
    """System prompt `name` (query, explain or ask) with the profile filled in."""
    profile = config.load()["profile"]
    return (template(name).replace("{field}", profile.get("field") or "research")
            .replace("{language}", profile.get("language") or "English"))


def export() -> list[Path]:
    """Write the default prompts to the prompts folder for editing. Never overwrites a copy."""
    folder = config.paths()["prompts"]
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for name, text in DEFAULTS.items():
        p = folder / f"{name}.txt"
        if not p.exists():
            p.write_text(text.strip() + "\n", encoding="utf-8")
            written.append(p)
    return written


def query_user(code: str, filename: str, language: str) -> str:
    return f"File: {filename} ({language})\n\n{code[:6000]}"


def passages_block(results: list[dict]) -> str:
    parts = []
    for i, r in enumerate(results, 1):
        head = f"[{i}] {r['citation']} | {r['heading']}"
        if r.get("labels"):
            head += f"\nLabels: {r['labels']}"
        parts.append(f"{head}\n{r['text']}")
    return "\n\n".join(parts)


PLAIN = ("The formulas in {which} are plain text taken from the PDF, not LaTeX, and parts may be missing or out of "
         "order (□ is a symbol that could not be read). Copy such a formula as it stands, between backticks instead of "
         "$ signs, and say that it should be checked on the page.")


def explain_user(code: str, filename: str, language: str, results: list[dict], question: str = "") -> str:
    q = question or "Explain how this code implements the theory in the passages."
    code_part = f"CODE ({filename}, {language}):\n```\n{code[:6000]}\n```\n\n" if code.strip() else ""
    plain = [f"[{i}]" for i, r in enumerate(results, 1) if r.get("engine") == "pymupdf"]
    note = PLAIN.replace("{which}", ", ".join(plain)) + "\n\n" if plain else ""
    return f"{code_part}PASSAGES:\n\n{passages_block(results)}\n\n{note}QUESTION: {q}"
