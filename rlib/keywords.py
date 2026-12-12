"""Keyword search: from code or a question to a query for the full-text index.

Without search models this is all there is, so it looks for the words that say what the code is about: those in
identifiers and comments, in British and American spelling, and twice those in the name of the file and of the
functions and classes."""
from __future__ import annotations

import re
import textwrap

STOP = set("""
a an and are as at be by for from has have if in into is it its of on or that the this to was were will with
def class return import from as self cls none true false null nil let var const function fn end then elif else
while for in range len print list dict tuple set int float str bool array np numpy scipy torch math plt pyplot
append extend zeros ones empty shape size reshape copy sum max min abs sqrt exp log arange linspace
rand randn seed value values result results tmp temp data out res idx index i j k n m x y z
get set update init main args kwargs lambda try except raise assert pass break continue yield with open file
std vector auto void double size_t include using namespace public private static new delete

what how why when where which who whose does did done doing can could should would may might must shall
there their them they these those then than also about between after before during each every some any many much more
most such very just only not our you your mine his her one two gets got explain describe means meaning difference
used use uses need needs take takes good happen happens
""".split())

# Names that say nothing about what is in the file or function.
DULL = set("test tests util utils helper helpers common misc run script setup example lib core old final untitled notebook demo".split())

# Where a function, class or program gets its name.
DEFINITIONS = [re.compile(p, re.M) for p in (
    r"^[ \t]*(?:(?:pub|public|private|static|async|export|pure|recursive|elemental|inline)\s+)*"
    r"(?:def|class|struct|function|subroutine|func|fn|module|program|procedure)\s+"
    r"(?:\([^)\n]*\)\s*)?(?:[\w, \[\]]+=\s*)?([A-Za-z_]\w*)",  # Python, Julia, Fortran, MATLAB, Rust, Go, JavaScript
    r"^(?!(?:return|if|while|for|else|elif|print|yield|assert|raise|import|from|with|not|new|delete|throw|case|do)\b)"
    r"(?:[\w:<>,*&\[\]]+\s+){1,8}[*&]*([A-Za-z_]\w*)\s*\([^;\n]*$",  # C, C++, Java (8: a page of prose stays quick)
    r"^[ \t]*(?:(?:const|let|var)\s+)?([A-Za-z_][\w.]*)\s*(?:<-|=)\s*(?:async\s+)?function\b",  # R, JavaScript
    r"^([A-Za-z_]\w*)\([^)\n]*\)\s*=[^=]",  # Julia: f(x) = ...
)]

# Your code may be spelt neighbour and the book neighbor: each is turned into the other.
SPELLINGS = [(re.compile(p), r) for p, r in (
    (r"is(ations?|e[ds]?|ers?|ing)$", r"iz\1"), (r"iz(ations?|e[ds]?|ers?|ing)$", r"is\1"),
    (r"ys(e[ds]?|ers?|ing)$", r"yz\1"), (r"yz(e[ds]?|ers?|ing)$", r"ys\1"),
    (r"(?<=..)our(s|ed|ing|al|able|less|hood|hoods)?$", r"or\1"),
    (r"(behavi|col|fav|flav|harb|hon|hum|lab|neighb|rig|tum|vap|vig)or(s|ed|ing|al|able|less|hood|hoods)?$", r"\1our\2"),
    (r"(cent|fib|lit|met)re(s?)$", r"\1er\2"), (r"(cent|fib|lit|met)er(s?)$", r"\1re\2"),
    (r"(cancel|channel|label|level|model|signal|travel|tunnel)l(ed|ers?|ing)$", r"\1\2"),
    (r"(cancel|channel|label|level|model|signal|travel|tunnel)(ed|ers?|ing)$", r"\1l\2"),
    (r"^grey", "gray"), (r"^gray", "grey"), (r"^disc(s?)$", r"disk\1"), (r"^disk(s?)$", r"disc\1"),
    (r"^(ana|cata)logue(s?)$", r"\1log\2"), (r"^(ana|cata)log(s?)$", r"\1logue\2"),
)]


def words(text: str) -> list[str]:
    """The words in a text or piece of code, in order, with identifiers split at underscores and capitals."""
    out = []
    for name in re.findall(r"[^\W\d_]\w*", text):  # letters of any language: Schrödinger is one word
        for part in re.split(r"_+|(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", name):
            part = part.lower()
            if len(part) >= 3 and part not in STOP and not part.isdigit():
                out.append(part)
    return out


def terms(text: str, limit: int = 40) -> list[str]:
    """The different words worth searching for, in order of appearance."""
    return list(dict.fromkeys(words(text)))[:limit]


def stem(filename: str) -> str:
    """The name of the file without its folder and extension."""
    return re.sub(r"\.[A-Za-z0-9]+$", "", filename.replace("\\", "/").split("/")[-1])


def names(code: str, filename: str = "") -> set[str]:
    """The words in the name of the file and of the functions and classes the code defines."""
    code = textwrap.dedent(code)
    found = [stem(filename), *(name for p in DEFINITIONS for name in p.findall(code))]
    return set(words(" ".join(found))) - DULL


def spellings(word: str) -> list[str]:
    """The word and its British or American twin, if it has one."""
    return list(dict.fromkeys([word, *(p.sub(r, word) for p, r in SPELLINGS)]))


def fts_query(found: list[str], twice=()) -> str:
    """Any of the words, for SQLite's full-text index. A word given more than once counts more."""
    return " OR ".join(f'"{s}"' for w in found for s in spellings(w) for _ in range(2 if w in twice else 1))
