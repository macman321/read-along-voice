"""Turn a whole text into one piece of audio plus one timing per word.

The text is cut into chunks at paragraph and sentence boundaries, each chunk
is spoken by the engine, the pieces are joined, and the word times are kept
continuous across the joins.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from .align import Token, align_tokens, estimate_timings, fill_missing, tidy
from .words import JS_WHITESPACE, Word, is_clause_end, split_sentences, tokenize

# Longest stretch of text given to the model in one go. Kokoro accepts about
# 510 phonemes at a time; this many characters stays under that for ordinary
# English, and the engine splits further by itself if it ever does not.
MAX_CHUNK_CHARS = 300

PAUSE_PARAGRAPH = 0.45  # seconds of silence added after a blank line
PAUSE_LINE = 0.2  # after a single line break
KEEP_LEAD = 0.12  # seconds of silence kept before the first sound of a chunk
KEEP_TAIL = 0.25  # and after its last sound

_WS = frozenset(JS_WHITESPACE)


class Engine(Protocol):
    """Anything that can speak a short piece of text."""

    sample_rate: int

    def speak(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, list[Token] | None]:
        """Return mono float32 audio and, if the engine has them, timed tokens.

        Token times are seconds from the start of the returned audio. Return
        ``None`` instead of tokens when the engine cannot time words.
        """
        ...


@dataclass
class Chunk:
    first: int  # index of the first word
    last: int  # index after the last word
    spoken: str  # text handed to the engine
    spans: list[tuple[int, int]]  # where each word sits in `spoken`
    pause_after: float = 0.0


@dataclass
class Speech:
    audio: np.ndarray
    sample_rate: int
    words: list[dict]  # {"text", "start", "end"}
    duration: float
    timings: str  # "model" or "estimated"
    chunks: int = 0
    estimated_words: int = 0
    notes: list[str] = field(default_factory=list)


def _spoken_text(text: str, words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    """The slice of text covering `words`, with every run of white space as one space."""
    start, end = words[0].start, words[-1].end
    out: list[str] = []
    index_of: dict[int, int] = {}  # original index -> index in the output
    previous_space = False
    for i in range(start, end):
        ch = text[i]
        if ch in _WS:
            if not previous_space:
                out.append(" ")
            previous_space = True
            continue
        previous_space = False
        index_of[i] = len(out)
        out.append(ch)
    spans = [(index_of[w.start], index_of[w.end - 1] + 1) for w in words]
    return "".join(out), spans


def _break_after(text: str, words: list[Word], k: int) -> float | None:
    """Pause after word k if a line break follows it, else None."""
    if k + 1 >= len(words):
        return None
    gap = text[words[k].end : words[k + 1].start]
    newlines = gap.count("\n") + gap.count(" ") + (gap.count("\r") if "\n" not in gap else 0)
    if newlines >= 2:
        return PAUSE_PARAGRAPH
    if newlines == 1 or " " in gap:
        return PAUSE_LINE
    return None


def plan_chunks(text: str, words: list[Word] | None = None, max_chars: int = MAX_CHUNK_CHARS) -> list[Chunk]:
    """Cut the words into chunks. Every word is in exactly one chunk, in order."""
    if words is None:
        words = tokenize(text)
    if not words:
        return []

    # 1. Pieces that must not be split further: sentences, cut again at line
    #    breaks and, when a sentence is very long, at a comma or similar.
    pieces: list[tuple[int, int, float]] = []  # first, last, pause_after
    for s_first, s_last in split_sentences(text, words):
        first = s_first
        for k in range(s_first, s_last):
            pause = _break_after(text, words, k)
            if pause is not None and k + 1 < s_last:
                pieces.append((first, k + 1, pause))
                first = k + 1
        pause = _break_after(text, words, s_last - 1)
        pieces.append((first, s_last, pause or 0.0))

    short: list[tuple[int, int, float]] = []
    for first, last, pause in pieces:
        while first < last:
            end = _fit(words, first, last, max_chars)
            short.append((first, end, pause if end == last else 0.0))
            first = end

    # 2. Pack neighbouring pieces of one paragraph into a chunk, so the voice
    #    flows from sentence to sentence.
    chunks: list[Chunk] = []
    group_first = None
    for first, last, pause in short:
        if group_first is None:
            group_first = first
        elif words[last - 1].end - words[group_first].start > max_chars:
            chunks.append(_chunk(text, words, group_first, first, 0.0))
            group_first = first
        if pause:
            chunks.append(_chunk(text, words, group_first, last, pause))
            group_first = None
    if group_first is not None:
        chunks.append(_chunk(text, words, group_first, len(words), 0.0))
    return chunks


def _chunk(text: str, words: list[Word], first: int, last: int, pause: float) -> Chunk:
    spoken, spans = _spoken_text(text, words[first:last])
    return Chunk(first, last, spoken, spans, pause)


def _fit(words: list[Word], first: int, last: int, max_chars: int) -> int:
    """Where a piece starting at `first` should stop (ported from the component's speechChunkEnd)."""
    length = 0
    last_fit = first + 1
    last_clause = -1
    for k in range(first, last):
        length += len(words[k].text) + (1 if k > first else 0)
        if length > max_chars and k > first:
            return last_clause if last_clause > first else last_fit
        last_fit = k + 1
        if is_clause_end(words[k].text):
            last_clause = k + 1
    return last


def _speech_bounds(audio: np.ndarray, sample_rate: int) -> tuple[float, float]:
    """Start and end of the audible part of a chunk, in seconds."""
    if audio.size == 0:
        return 0.0, 0.0
    level = np.abs(audio)
    peak = float(level.max())
    if peak <= 1e-4:
        return 0.0, audio.size / sample_rate
    loud = np.flatnonzero(level > max(peak * 0.03, 1e-4))
    return float(loud[0]) / sample_rate, float(loud[-1] + 1) / sample_rate


def synthesize(text: str, voice: str, speed: float, engine: Engine) -> Speech:
    """Speak `text` and return audio plus one timing per component word."""
    words = tokenize(text)
    if not words:
        raise ValueError("The text has no words to speak. Send some text with letters or digits in it.")
    sample_rate = int(engine.sample_rate)
    chunks = plan_chunks(text, words)
    parts: list[np.ndarray] = []
    timings: list[tuple[float, float]] = []
    samples = 0
    any_model = False
    estimated = 0

    for chunk in chunks:
        audio, tokens = engine.speak(chunk.spoken, voice, speed)
        audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        offset = samples / sample_rate
        length = audio.size / sample_rate
        texts = [w.text for w in words[chunk.first : chunk.last]]
        lead, tail = _speech_bounds(audio, sample_rate)
        if tokens:
            found = align_tokens(chunk.spoken, chunk.spans, tokens)
            # Ignore times that point outside this chunk's audio.
            found = [t if t is not None and -0.001 <= t[0] <= length + 0.05 else None for t in found]
            missing = sum(1 for t in found if t is None)
            if missing < len(found):
                any_model = True
            estimated += missing
            local = fill_missing(texts, found, lead, tail)
        else:
            estimated += len(texts)
            local = estimate_timings(texts, lead, tail)
        local = tidy(local, length)
        # The model leaves 0.3 to 0.5 s of silence at each end of a chunk. Keep a
        # little, so chunks join with a natural gap instead of a long one.
        head = min(lead - KEEP_LEAD, local[0][0] - 0.05)
        cut_head = int(max(head, 0.0) * sample_rate)
        keep_until = max(tail + KEEP_TAIL, local[-1][1] + 0.05)
        cut_tail = max(audio.size - max(int(keep_until * sample_rate), cut_head), 0)
        if cut_head or cut_tail:
            audio = audio[cut_head : audio.size - cut_tail]
            shift = cut_head / sample_rate
            local = tidy([(s - shift, e - shift) for s, e in local], audio.size / sample_rate)
        timings.extend((offset + s, offset + e) for s, e in local)
        parts.append(audio)
        samples += audio.size
        if chunk.pause_after and chunk is not chunks[-1]:
            silence = np.zeros(int(round(chunk.pause_after * sample_rate / max(speed, 0.25))), dtype=np.float32)
            parts.append(silence)
            samples += silence.size

    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    duration = audio.size / sample_rate
    timings = tidy(timings, duration)
    if len(timings) != len(words):  # cannot happen; refuse rather than return a wrong count
        raise RuntimeError("internal error: timing count does not match word count")
    return Speech(
        audio=audio,
        sample_rate=sample_rate,
        words=[{"text": w.text, "start": round(s, 3), "end": round(e, 3)} for w, (s, e) in zip(words, timings)],
        duration=round(duration, 3),
        timings="model" if any_model and estimated * 2 <= len(words) else "estimated",
        chunks=len(chunks),
        estimated_words=estimated,
    )
