"""One real end-to-end test: loads Kokoro and speaks. Slow, and needs the model.

    pytest -m slow

It is skipped by default (see pyproject.toml) and never runs in CI.
"""

import shutil

import numpy as np
import pytest

from read_along_voice.words import tokenize

pytestmark = pytest.mark.slow

TEXT = (
    "It cost $5.50 on Jan. 3rd, 2024 — don't you think? “Well,” said Dr. Smith, "
    "‘that's 50% off…’ (a state-of-the-art deal) at 3:30 p.m. & more!\n\n"
    "The rabbit-hole went straight on like a tunnel for some way, and then dipped suddenly down."
)


@pytest.fixture(scope="module")
def engine():
    pytest.importorskip("kokoro", reason="install the model with: uv sync --extra kokoro")
    from read_along_voice.cli import _quiet_libraries
    from read_along_voice.engine import KokoroEngine

    _quiet_libraries()
    return KokoroEngine()


def test_real_speech_lines_up_with_the_component_words(engine):
    from read_along_voice.synth import synthesize

    speech = synthesize(TEXT, "af_heart", 1.0, engine)
    words = tokenize(TEXT)
    assert [w["text"] for w in speech.words] == [w.text for w in words]
    assert speech.timings == "model"
    assert speech.estimated_words == 0
    assert speech.sample_rate == 24000
    assert 12 < speech.duration < 40
    assert speech.duration == pytest.approx(len(speech.audio) / 24000, abs=0.001)
    previous = 0.0
    for w in speech.words:
        assert 0 <= w["start"] <= w["end"] <= speech.duration
        assert w["start"] >= previous
        previous = w["start"]
        assert w["end"] - w["start"] < 4  # no word takes four seconds
    # "$5.50" is one word for the component and is spoken as five words: it must take a while.
    money = speech.words[2]
    assert money["text"] == "$5.50" and money["end"] - money["start"] > 0.8
    # There is sound where words are and (near) silence in the pause between the paragraphs.
    level = np.abs(speech.audio)
    for w in speech.words:
        a, b = int(w["start"] * 24000), max(int(w["end"] * 24000), int(w["start"] * 24000) + 240)
        assert level[a:b].max() > 0.02, w
    last_of_first = next(k for k, w in enumerate(speech.words) if w["text"] == "more!")
    gap_start = int(speech.words[last_of_first]["end"] * 24000) + 6000
    gap_end = int(speech.words[last_of_first + 1]["start"] * 24000) - 3600
    assert gap_end > gap_start and level[gap_start:gap_end].max() < 0.02


def test_real_server_round_trip(engine, tmp_path):
    from fastapi.testclient import TestClient

    from read_along_voice.config import Config, validate
    from read_along_voice.server import create_app

    fmt = "m4a" if shutil.which("ffmpeg") else "wav"
    config = validate(Config(cache_dir=str(tmp_path / "cache"), base_dir=tmp_path, default_format=fmt))
    client = TestClient(create_app(config, engine, installed_voices=engine.installed_voices), base_url="http://127.0.0.1:8123")
    text = "Alice was beginning to get very tired of sitting by her sister on the bank."
    data = client.post("/speak", json={"text": text, "voice": "af_heart", "speed": 1.25}).json()
    assert data["word_count"] == len(tokenize(text)) == 15
    assert data["timings"] == "model" and data["cached"] is False
    assert 2 < data["duration"] < 8
    audio = client.get(data["audio_path"])
    assert audio.status_code == 200 and len(audio.content) > 5000
    assert client.post("/speak", json={"text": text, "voice": "af_heart", "speed": 1.25}).json()["cached"] is True
    voices = {v["id"]: v for v in client.get("/voices").json()["voices"]}
    assert voices["af_heart"]["installed"] is True
