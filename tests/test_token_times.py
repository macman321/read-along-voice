"""The arithmetic that turns the model's predicted durations into token times."""

import pytest

from read_along_voice.engine import token_times

VOCAB = {ch: n for n, ch in enumerate("abcdefghijklmnopqrstuvwxyz ,.")}


def test_two_words():
    # durations: [start, h, i, space, y, o, end], in steps of 1/40 s
    times = token_times([("hi", True), ("yo", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)
    # leading silence is counted from (5 - 3) steps; the space is cut in half
    assert times[0] == (pytest.approx(2 / 40), pytest.approx((2 + 8 + 1) / 40))
    assert times[1] == (pytest.approx(11 / 40), pytest.approx((2 + 8 + 2 + 12) / 40))


def test_unknown_phoneme_characters_do_not_shift_later_words():
    # "[" and "]" are not in the vocabulary, so the model never saw them and
    # there is no duration for them. The following word must still be on time.
    clean = token_times([("hi", True), ("yo", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)
    noisy = token_times([("[hi]", True), ("yo", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)
    assert noisy == clean


def test_token_without_phonemes_has_no_time_and_does_not_shift_others():
    times = token_times([("", False), ("hi", True), ("yo", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)
    assert times[0] is None
    assert times[1:] == token_times([("hi", True), ("yo", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)


def test_times_never_run_past_the_durations():
    # More tokens than durations (text cut off by the model): the rest get no time.
    times = token_times([("hi", True), ("yo", True), ("abc", False)], [5, 4, 4, 2, 6, 6, 3], VOCAB)
    assert times[0] is not None and times[2] is None
    assert token_times([("hi", False)], [1, 1], VOCAB) == [None]
    assert token_times([], [1, 2, 3], VOCAB) == []


def test_times_are_in_order_and_within_the_total():
    tokens = [("ab", True), ("", True), ("c", False), (",", True), ("def", False), (".", False)]
    durations = [4, 3, 3, 1, 2, 5, 2, 1, 4, 4, 4, 6, 8]
    times = [t for t in token_times(tokens, durations, VOCAB) if t]
    assert len(times) == 5
    total = sum(durations) / 40
    previous = 0
    for start, end in times:
        assert previous <= start <= end <= total
        previous = end
