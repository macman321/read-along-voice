"""The heart of the project: whatever the model returns, the component gets one sane timing per word."""

import json
import math
from pathlib import Path

import pytest

from read_along_voice.align import Token, align_tokens, estimate_timings, fill_missing, tidy
from read_along_voice.synth import plan_chunks, synthesize
from read_along_voice.words import tokenize

from .conftest import FakeEngine

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "words.json").read_text(encoding="utf-8"))["cases"]
WITH_WORDS = [c for c in FIXTURES if c["words"]]
MODES = ["spacy", "whole", "holes", "untimed", "none", "garbage", "rewritten", "silent", "shifted"]


def check(words, duration, expected_texts):
    """The guarantees from align.py, checked on a finished result."""
    assert [w["text"] for w in words] == expected_texts
    previous = 0.0
    for w in words:
        assert set(w) == {"text", "start", "end"}
        assert math.isfinite(w["start"]) and math.isfinite(w["end"])
        assert 0 <= w["start"] <= w["end"] <= duration + 1e-9
        assert w["start"] >= previous
        previous = w["start"]
    for a, b in zip(words, words[1:]):
        assert a["end"] <= b["start"] + 1e-9


@pytest.mark.parametrize("mode", MODES)
def test_count_always_matches_the_component(mode):
    """Every fixture text, through every kind of unhelpful model output."""
    engine = FakeEngine(mode)
    checked = 0
    for case in WITH_WORDS:
        speech = synthesize(case["text"], "af_heart", 1.0, engine)
        check(speech.words, speech.duration, [w["text"] for w in case["words"]])  # the JavaScript word list
        checked += len(speech.words)
    assert checked > 1500


@pytest.mark.parametrize("speed", [0.5, 1.0, 2.0])
def test_speeds(speed):
    text = "“Well,” said Dr. Smith, ‘that\'s 50% off…’ (a state-of-the-art deal) at 3:30 p.m. & more!\n\nIt cost $5.50—really."
    speech = synthesize(text, "af_heart", speed, FakeEngine())
    check(speech.words, speech.duration, [w.text for w in tokenize(text)])


def spans_of(spoken):
    return [(w.start, w.end) for w in tokenize(spoken)]


def test_currency_is_one_word_with_the_time_of_the_number():
    spoken = "It cost $5 today."
    tokens = [
        Token("It", " ", 0.1, 0.2), Token("cost", " ", 0.2, 0.5), Token("$", "", None, None),
        Token("5", " ", 0.5, 1.2), Token("today", "", 1.2, 1.6), Token(".", "", 1.6, 1.7),
    ]  # fmt: skip
    assert align_tokens(spoken, spans_of(spoken), tokens) == [(0.1, 0.2), (0.2, 0.5), (0.5, 1.2), (1.2, 1.6)]


def test_punctuation_does_not_stretch_the_word():
    spoken = "“Well,” said she"
    tokens = [
        Token("“", "", 0.0, 0.1), Token("Well", "", 0.1, 0.4), Token(",", "", 0.4, 0.5), Token("”", " ", 0.5, 0.6),
        Token("said", " ", 0.6, 0.8), Token("she", "", 0.8, 1.0),
    ]  # fmt: skip
    assert align_tokens(spoken, spans_of(spoken), tokens)[0] == (0.1, 0.4)


def test_several_tokens_in_one_word_are_joined():
    spoken = "a state-of-the-art deal"
    tokens = [Token("a", " ", 0.0, 0.1)]
    at = 0.1
    for piece in ["state", "-", "of", "-", "the", "-", "art"]:
        tokens.append(Token(piece, " " if piece == "art" else "", at, at + 0.1))
        at += 0.1
    tokens.append(Token("deal", "", at, at + 0.3))
    got = align_tokens(spoken, spans_of(spoken), tokens)
    assert got[1] == (pytest.approx(0.1), pytest.approx(0.8))
    assert len(got) == 3


def test_one_token_over_several_words_is_shared_by_length():
    spoken = "New York City"
    got = align_tokens(spoken, spans_of(spoken), [Token("New York City", "", 1.0, 2.1)])
    assert [round(s, 3) for s, _ in got] == [1.0, 1.3, 1.7]
    assert got[-1][1] == pytest.approx(2.1)


def test_em_dash_words():
    spoken = "word—another"
    assert [w.text for w in tokenize(spoken)] == ["word—", "another"]
    tokens = [Token("word", "", 0.0, 0.4), Token("—", "", 0.4, 0.5), Token("another", "", 0.5, 1.0)]
    assert align_tokens(spoken, spans_of(spoken), tokens) == [(0.0, 0.4), (0.5, 1.0)]


def test_tokens_between_words_are_ignored():
    spoken = "salt & pepper"  # the component does not count "&" as a word
    tokens = [Token("salt", " ", 0.0, 0.3), Token("&", " ", 0.3, 0.5), Token("pepper", "", 0.5, 0.9)]
    assert align_tokens(spoken, spans_of(spoken), tokens) == [(0.0, 0.3), (0.5, 0.9)]


def test_text_changed_by_the_model_still_lines_up():
    spoken = "Hello there, General Kenobi!"
    tokens = [Token("hello", " ", 0.0, 0.3), Token("there", "  ", 0.3, 0.6), Token("general", " ", 0.7, 1.0), Token("kenobi", "", 1.0, 1.5)]
    got = align_tokens(spoken, spans_of(spoken), tokens)
    assert len(got) == 4
    assert [t is not None for t in got] == [True, True, True, True]
    assert got[2] == (0.7, 1.0)


def test_no_tokens_gives_no_times_but_the_right_count():
    spoken = "one two three"
    assert align_tokens(spoken, spans_of(spoken), []) == [None, None, None]


def test_fill_missing_spreads_words_between_neighbours():
    words = ["one", "two", "three", "four"]
    got = fill_missing(words, [(0.0, 0.5), None, None, (2.0, 2.5)], 0.0, 3.0)
    assert got[0] == (0.0, 0.5) and got[3] == (2.0, 2.5)
    assert 0.5 <= got[1][0] < got[1][1] <= got[2][0] < got[2][1] <= 2.0


def test_fill_missing_uses_the_window_at_the_edges():
    got = fill_missing(["a", "b"], [None, None], 1.0, 2.0)
    assert got[0][0] == 1.0 and got[1][1] <= 2.0 and got[0][1] <= got[1][0]
    got = fill_missing(["a", "b", "c"], [None, (1.0, 1.2), None], 0.5, 2.0)
    assert got[0][0] == 0.5 and got[0][1] <= 1.0 and got[2][0] >= 1.2 and got[2][1] <= 2.0


def test_fill_missing_gives_longer_words_more_time():
    got = estimate_timings(["a", "extraordinary", "b"], 0.0, 3.0)
    assert got[1][1] - got[1][0] > got[0][1] - got[0][0]


def test_fill_missing_rejects_mismatched_lengths():
    with pytest.raises(ValueError):
        fill_missing(["a"], [], 0, 1)


def test_tidy_repairs_anything():
    nan = float("nan")
    got = tidy([(-1, 0.5), (0.4, 0.3), (nan, nan), (99, 100), (2, 1)], 3.0)
    assert len(got) == 5
    previous = 0
    for s, e in got:
        assert 0 <= s <= e <= 3.0 and s >= previous
        previous = s


def test_empty_window():
    assert fill_missing(["a", "b"], [None, None], 5.0, 5.0) == [(5.0, 5.0), (5.0, 5.0)]


# ---- chunking ----


def test_every_word_is_in_exactly_one_chunk():
    for case in WITH_WORDS:
        words = tokenize(case["text"])
        chunks = plan_chunks(case["text"], words, max_chars=40)
        assert [(c.first, c.last) for c in chunks][0][0] == 0
        assert chunks[-1].last == len(words)
        for a, b in zip(chunks, chunks[1:]):
            assert a.last == b.first
        for c in chunks:
            assert c.last > c.first
            assert [c.spoken[s:e] for s, e in c.spans] == [w.text for w in words[c.first : c.last]]


def test_paragraphs_are_separate_chunks_with_a_pause():
    text = "Chapter 1\n\nDown the Rabbit-Hole\n\nAlice was tired. She sat.\nNext line."
    chunks = plan_chunks(text)
    assert [c.spoken for c in chunks] == ["Chapter 1", "Down the Rabbit-Hole", "Alice was tired. She sat.", "Next line."]
    assert [c.pause_after > 0 for c in chunks] == [True, True, True, False]
    assert chunks[0].pause_after > chunks[2].pause_after


def test_sentences_are_packed_up_to_the_limit():
    text = " ".join(f"Sentence number {n} is here." for n in range(40))
    chunks = plan_chunks(text, max_chars=120)
    assert len(chunks) > 5
    assert all(len(c.spoken) <= 120 for c in chunks)
    assert all(c.spoken.endswith(".") for c in chunks)


def test_a_very_long_sentence_is_cut_at_a_comma():
    text = ", ".join(["this clause goes on for a while"] * 30) + "."
    chunks = plan_chunks(text, max_chars=200)
    assert len(chunks) > 3
    assert all(len(c.spoken) <= 200 for c in chunks)
    assert all(c.spoken.endswith((",", ".")) for c in chunks)


def test_a_single_huge_word_still_works():
    text = "a" * 5000 + " b"
    speech = synthesize(text, "af_heart", 1.0, FakeEngine())
    assert len(speech.words) == 2


def test_times_continue_across_chunks_and_pauses():
    text = "First paragraph here.\n\nSecond paragraph here.\n\nThird one."
    engine = FakeEngine()
    speech = synthesize(text, "af_heart", 1.0, engine)
    assert len(engine.calls) == 3
    starts = [w["start"] for w in speech.words]
    assert starts == sorted(starts)
    # The first word of the second paragraph starts after all of the first paragraph's audio plus the pause.
    first_chunk_seconds = 0.2 + 0.06 * len("First paragraph here.")
    assert speech.words[3]["start"] >= first_chunk_seconds + 0.4
    assert speech.duration == pytest.approx(len(speech.audio) / engine.sample_rate, abs=0.001)
    assert speech.timings == "model"


def test_timings_are_labelled_estimated_when_the_model_gives_none():
    assert synthesize("Hola, ¿qué tal?", "ef_dora", 1.0, FakeEngine("none")).timings == "estimated"
    assert synthesize("One two three.", "af_heart", 1.0, FakeEngine("untimed")).timings == "estimated"


def test_no_words_is_an_error():
    with pytest.raises(ValueError, match="no words"):
        synthesize("… — !!!", "af_heart", 1.0, FakeEngine())
