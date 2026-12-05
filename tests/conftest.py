"""Shared test helpers: a stand-in for the speech model, so tests need no model and run in milliseconds."""

from __future__ import annotations

import re

import numpy as np
import pytest

from read_along_voice.align import Token
from read_along_voice.config import Config, validate

SAMPLE_RATE = 8000


class FakeEngine:
    """Pretends to speak: 60 ms of quiet noise per character, and tokens cut the way a
    speech model cuts them (punctuation split off, "$5" as two tokens), not the way the
    component does.

    `mode` selects how unhelpful the tokens are:
      spacy     punctuation split from words, currency signs untimed (like the real model)
      whole     the entire chunk as one token
      holes     like spacy, but every third token has no time
      untimed   tokens with no times at all
      none      no tokens (like a non-English voice)
      garbage   times that are NaN, negative, backwards or far past the end
      rewritten the model changed the text (lower-cased, some characters dropped)
      silent    no audio at all
      shifted   every token reports the text of its neighbour (worst-case mismatch)
    """

    sample_rate = SAMPLE_RATE

    def __init__(self, mode: str = "spacy"):
        self.mode = mode
        self.calls: list[tuple[str, str, float]] = []
        self.loaded = True

    def speak(self, text, voice, speed):
        self.calls.append((text, voice, speed))
        seconds = 0.2 + 0.06 * len(text) / speed
        rng = np.random.default_rng(len(text))
        audio = (rng.standard_normal(int(seconds * SAMPLE_RATE)) * 0.1).astype(np.float32)
        audio[: int(0.1 * SAMPLE_RATE)] = 0
        audio[-int(0.1 * SAMPLE_RATE) :] = 0
        if self.mode == "silent":
            return np.zeros(0, dtype=np.float32), []
        if self.mode == "none":
            return audio, None
        if self.mode == "whole":
            return audio, [Token(text, "", 0.1, seconds - 0.1)]

        # Split like a tokenizer for a speech model would: words, numbers, single punctuation marks.
        pieces = [(m.group(), m.start(), m.end()) for m in re.finditer(r"[^\W_]+(?:['’][^\W_]+)?|[^\w\s]|_", text)]
        tokens = []
        for k, (piece, a, b) in enumerate(pieces):
            nxt = pieces[k + 1][1] if k + 1 < len(pieces) else len(text)
            start = 0.1 + 0.06 * a / speed
            end = 0.1 + 0.06 * b / speed
            if piece in "$£€#":
                start = end = None  # spoken as part of the number that follows
            tokens.append(Token(piece, text[b:nxt], start, end))
        if self.mode == "holes":
            for k, t in enumerate(tokens):
                if k % 3 == 1:
                    t.start = t.end = None
        elif self.mode == "untimed":
            for t in tokens:
                t.start = t.end = None
        elif self.mode == "garbage":
            junk = [float("nan"), -5.0, 1e9, float("inf"), None]
            for k, t in enumerate(tokens):
                t.start, t.end = junk[k % 5], junk[(k + 2) % 5]
                if k % 7 == 0:
                    t.start, t.end = seconds * 0.9, seconds * 0.1  # backwards
        elif self.mode == "rewritten":
            for k, t in enumerate(tokens):
                t.text = t.text.lower()
                if k % 4 == 2:
                    t.text = t.text[1:]
                if k % 5 == 3:
                    t.whitespace = "  "
        elif self.mode == "shifted":
            texts = [t.text for t in tokens]
            for k, t in enumerate(tokens):
                t.text = texts[(k + 1) % len(texts)] + "x"
        return audio, tokens


@pytest.fixture
def fake_engine():
    return FakeEngine()


@pytest.fixture
def config(tmp_path):
    return validate(Config(cache_dir=str(tmp_path / "cache"), base_dir=tmp_path, ffmpeg="ffmpeg"))
