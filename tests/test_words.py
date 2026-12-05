"""The Python word splitter must agree with the component's JavaScript one."""

import json
from pathlib import Path

import pytest

from read_along_voice.words import split_sentences, tokenize, utf16_offset

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "words.json").read_text(encoding="utf-8"))["cases"]


def test_fixture_file_is_substantial():
    assert len(FIXTURES) > 400
    assert sum(len(c["words"]) for c in FIXTURES) > 1500


@pytest.mark.parametrize("case", FIXTURES, ids=lambda c: repr(c["text"][:30]))
def test_same_words_as_the_component(case):
    text = case["text"]
    words = tokenize(text)
    assert [w.text for w in words] == [w["text"] for w in case["words"]]
    # The component's offsets are UTF-16 indexes; ours are code points.
    assert [(utf16_offset(text, w.start), utf16_offset(text, w.end)) for w in words] == [
        (w["start"], w["end"]) for w in case["words"]
    ]
    for w in words:
        assert text[w.start : w.end] == w.text


@pytest.mark.parametrize("case", FIXTURES, ids=lambda c: repr(c["text"][:30]))
def test_same_sentences_as_the_component(case):
    assert [list(s) for s in split_sentences(case["text"])] == case["sentences"]


def test_none_and_empty():
    assert tokenize("") == []
    assert tokenize(None) == []
    assert split_sentences("") == []
