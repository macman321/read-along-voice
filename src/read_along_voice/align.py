"""Map the speech model's tokens back onto the component's words.

The speech model splits text its own way: "$5" becomes two tokens ("$" and
"5", spoken as "five dollars"), "Well," becomes "Well" and ",", and some
tokens come back with no time at all. The <read-along> component needs
exactly one start/end per *its* word, in order. This module does that
mapping and guarantees three things for any input:

1. The result has exactly one entry per component word.
2. Every time is finite, not negative and not after the end of the audio.
3. Start times never go backwards, and each end is at or after its start.

Nothing here imports the model, so it is tested on its own.
"""

from __future__ import annotations

import difflib
import math
from dataclasses import dataclass

from .words import CLAUSE_END, SENTENCE_END, is_word_char


@dataclass
class Token:
    """One token from the speech model.

    ``text`` plus ``whitespace`` of all tokens, joined, is the text that was
    spoken. ``start``/``end`` are seconds, or ``None`` when the model gave no
    time for this token.
    """

    text: str
    whitespace: str = ""
    start: float | None = None
    end: float | None = None


Span = tuple[int, int]
Timing = tuple[float, float]
MaybeTiming = tuple[float, float] | None


def _usable(start, end) -> bool:
    try:
        return start is not None and end is not None and math.isfinite(start) and math.isfinite(end)
    except TypeError:
        return False


def _token_spans(tokens: list[Token]) -> tuple[str, list[Span]]:
    """Where each token sits in the string the tokens spell out."""
    parts, spans, at = [], [], 0
    for t in tokens:
        text = t.text or ""
        spans.append((at, at + len(text)))
        at += len(text) + len(t.whitespace or "")
        parts.append(text + (t.whitespace or ""))
    return "".join(parts), spans


def _position_map(token_string: str, spoken: str) -> list[int]:
    """For every index in ``token_string``, the matching index in ``spoken``.

    Used only when the model changed the text (it should not, but a model
    update might). Characters are matched with a diff; unmatched ones take
    the position of the nearest match before them.
    """
    mapping = [-1] * (len(token_string) + 1)
    matcher = difflib.SequenceMatcher(None, token_string, spoken, autojunk=False)
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            mapping[a + k] = b + k
    last = 0
    for i in range(len(mapping)):
        if mapping[i] < 0:
            mapping[i] = last
        else:
            last = mapping[i] + 1
    # Keep it monotonic and inside the string.
    high = 0
    for i in range(len(mapping)):
        high = max(high, min(mapping[i], len(spoken)))
        mapping[i] = high
    return mapping


def align_tokens(spoken: str, word_spans: list[Span], tokens: list[Token]) -> list[MaybeTiming]:
    """Give each word the time of the tokens that overlap it.

    ``spoken`` is the text handed to the model; ``word_spans`` are the
    component's words as (start, end) positions in it, in order. Returns one
    entry per word: (start, end) in seconds, or ``None`` when no token with a
    time landed on the word. ``fill_missing`` deals with the ``None`` ones.
    """
    token_string, spans = _token_spans(tokens)
    if token_string.rstrip() != spoken.rstrip():
        mapping = _position_map(token_string, spoken)
        spans = [(mapping[a], max(mapping[a], mapping[b - 1] + 1 if b > a else mapping[a])) for a, b in spans]

    # pieces[k] = (start, end, has_word_char) for every timed token part on word k
    pieces: list[list[tuple[float, float, bool]]] = [[] for _ in word_spans]
    first = 0  # first word that can still overlap the current token
    for token, (a, b) in zip(tokens, spans):
        if b <= a or not _usable(token.start, token.end):
            continue
        start, end = float(token.start), float(token.end)
        if end < start:
            end = start
        while first < len(word_spans) and word_spans[first][1] <= a:
            first += 1
        overlaps = []
        k = first
        while k < len(word_spans) and word_spans[k][0] < b:
            lo, hi = max(a, word_spans[k][0]), min(b, word_spans[k][1])
            if hi > lo:
                overlaps.append((k, lo, hi))
            k += 1
        if not overlaps:
            continue  # a token between words, such as a lone "&" or dash
        # A token that covers several words shares its time between them by length.
        total = sum(hi - lo for _, lo, hi in overlaps)
        at = start
        for n, (k, lo, hi) in enumerate(overlaps):
            # The last share ends exactly where the token ends (no rounding drift).
            stop = end if n == len(overlaps) - 1 else at + (end - start) * (hi - lo) / total
            wordy = any(is_word_char(ch) for ch in spoken[lo:hi])
            pieces[k].append((at, stop, wordy))
            at = stop

    out: list[MaybeTiming] = []
    for word_pieces in pieces:
        # Prefer the tokens that are spoken (letters, digits) over punctuation
        # tokens, so "word," ends where the word ends, not after the comma.
        chosen = [p for p in word_pieces if p[2]] or word_pieces
        out.append((min(p[0] for p in chosen), max(p[1] for p in chosen)) if chosen else None)
    return out


def word_weight(word: str) -> tuple[float, float]:
    """Rough spoken length of a word and of the pause after it.

    Same idea as the component's ``wordUnits``: letters and digits, plus a
    pause for punctuation that ends a sentence or clause.
    """
    letters = sum(1 for ch in word if is_word_char(ch))
    speak = min(max(letters, 1), 14) + 1.5
    if SENTENCE_END.search(word):
        pause = 6.0
    elif CLAUSE_END.search(word):
        pause = 3.0
    else:
        pause = 0.0
    return speak, pause


def fill_missing(
    words: list[str], timings: list[MaybeTiming], window_start: float, window_end: float
) -> list[Timing]:
    """Estimate a time for every word that has none.

    A run of words without times is spread over the gap between the timed
    words around it (or the edges of the window), in proportion to how long
    each word probably takes to say.
    """
    if len(words) != len(timings):
        raise ValueError("words and timings must have the same length")
    window_end = max(window_end, window_start)
    out: list[Timing | None] = list(timings)  # type: ignore[arg-type]
    n = len(words)
    k = 0
    while k < n:
        if out[k] is not None:
            k += 1
            continue
        run_end = k
        while run_end < n and out[run_end] is None:
            run_end += 1
        left = out[k - 1][1] if k > 0 else window_start  # type: ignore[index]
        right = out[run_end][0] if run_end < n else window_end  # type: ignore[index]
        left = min(max(left, window_start), window_end)
        right = min(max(right, left), window_end)
        weights = [word_weight(w) for w in words[k:run_end]]
        # No pause after the last word of the run if a timed word follows directly.
        total = sum(s + p for s, p in weights) - (weights[-1][1] if run_end < n else 0.0)
        at = left
        for i, (speak, pause) in enumerate(weights):
            scale = (right - left) / total if total > 0 else 0.0
            out[k + i] = (at, at + speak * scale)
            at += (speak + pause) * scale
        k = run_end
    return out  # type: ignore[return-value]


def tidy(timings: list[Timing], duration: float) -> list[Timing]:
    """Enforce the guarantees: inside the audio, in order, end not before start."""
    duration = max(float(duration), 0.0)
    out = []
    floor = 0.0
    for start, end in timings:
        start = float(start) if _usable(start, start) else floor
        end = float(end) if _usable(end, end) else start
        start = min(max(start, floor), duration)
        end = min(max(end, start), duration)
        out.append((start, end))
        floor = start
    # A word may not run into the next word's start.
    for k in range(len(out) - 1):
        nxt = out[k + 1][0]
        if out[k][1] > nxt:
            out[k] = (out[k][0], nxt)
    return out


def estimate_timings(words: list[str], window_start: float, window_end: float) -> list[Timing]:
    """Timings for a stretch of audio the model gave no token times for."""
    return fill_missing(words, [None] * len(words), window_start, window_end)
