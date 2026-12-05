"""Word and sentence splitting, ported from the <read-along> component.

This file is a line-for-line port of ``tokenize`` and ``splitSentences`` in
the component's ``src/core.js``. The server must find exactly the same words
as the component does in the browser, because the component expects one
timing per word. ``tests/test_words.py`` checks this port against the output
of the real JavaScript functions (``tests/fixtures/words.json``).

If the component's rule ever changes, change it here too and regenerate the
fixtures with ``node scripts/make_fixtures.mjs``.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# JavaScript's \s. Python's \s is close but not the same (it leaves out
# U+FEFF and adds a few control characters), so the set is spelled out.
JS_WHITESPACE = (
    "\t\n\x0b\x0c\r   "
    "           "
    "    　﻿"
)
_WS = re.escape(JS_WHITESPACE)

# A token is a run of non-space characters. An em dash glues two words
# together in print ("word—another"), so it also ends a token.
# JS: /[^\s—]+—*|—+/gu
TOKEN = re.compile(f"[^{_WS}—]+—*|—+")

LEADING_PUNCT = re.compile(r"^[\"'“‘«(\[]+")
SENTENCE_END = re.compile(r"[.!?…]+[\"'”’»)\]]*—*$")
CLAUSE_END = re.compile(r"[,;:—–)][\"'”’]*$")
ABBREVIATIONS = frozenset(
    [
        "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "mt", "messrs", "gen", "col", "capt", "lt", "sgt",
        "rev", "hon", "e.g", "i.e", "cf", "vol", "fig", "approx",
    ]
)  # fmt: skip


@dataclass(frozen=True)
class Word:
    """One word as the component sees it. ``start``/``end`` index into the text (end not included)."""

    text: str
    start: int
    end: int


def is_letter(ch: str) -> bool:
    """JS ``\\p{L}``."""
    return unicodedata.category(ch).startswith("L")


def is_word_char(ch: str) -> bool:
    """JS ``[\\p{L}\\p{N}]``: a letter or a digit in any script."""
    return unicodedata.category(ch)[0] in "LN"


def has_word_char(text: str) -> bool:
    return any(is_word_char(ch) for ch in text)


def tokenize(text: str) -> list[Word]:
    """Split text into words, exactly as the component does.

    Tokens with no letter or digit (a lone dash, a stray quote mark) are not
    words and are left out.
    """
    out = []
    for m in TOKEN.finditer(text or ""):
        if has_word_char(m.group()):
            out.append(Word(m.group(), m.start(), m.end()))
    return out


def utf16_offset(text: str, index: int) -> int:
    """Convert a Python string index to a JavaScript (UTF-16) string index."""
    return index + sum(1 for ch in text[:index] if ord(ch) > 0xFFFF)


def _is_abbreviation(token: str, next_token: str) -> bool:
    core = LEADING_PUNCT.sub("", token)
    if not core.endswith("."):
        return False  # only a full stop can be an abbreviation mark
    bare = core.rstrip(".").lower()
    if bare in ABBREVIATIONS:
        return True
    head = core[:-1]
    if len(head) == 1 and unicodedata.category(head) == "Lu" and core != "I.":
        return True  # an initial: "J. Smith"
    parts = bare.split(".")
    if len(parts) >= 2 and all(len(p) == 1 and is_letter(p) for p in parts):
        return True  # "U.S." or "p.m."
    if bare == "no" and next_token[:1] in "0123456789" and next_token:
        return True  # "No. 5"
    return False


def _starts_lowercase(token: str) -> bool:
    core = LEADING_PUNCT.sub("", token)
    first = next((ch for ch in core if is_letter(ch)), None)
    if first is None or core.index(first) > 0:
        return False  # starts with a digit or symbol
    return first == first.lower() and first != first.upper()


_GAP_END = re.compile(r"[.!?…]")


def split_sentences(text: str, words: list[Word] | None = None) -> list[tuple[int, int]]:
    """Group words into sentences. Returns word-index ranges, end not included."""
    if words is None:
        words = tokenize(text)
    out = []
    start = 0
    for k in range(len(words) - 1):
        nxt = words[k + 1]
        if SENTENCE_END.search(words[k].text):
            ended = not _is_abbreviation(words[k].text, nxt.text)
        else:
            ended = bool(_GAP_END.search(text[words[k].end : nxt.start]))
        if ended and not _starts_lowercase(nxt.text):
            out.append((start, k + 1))
            start = k + 1
    if len(words) > start:
        out.append((start, len(words)))
    return out


def is_clause_end(word: str) -> bool:
    return bool(CLAUSE_END.search(word))
