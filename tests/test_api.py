"""The HTTP API, with the model replaced by a fake so these run in milliseconds."""

import base64
import json
import wave

import pytest
from fastapi.testclient import TestClient

from read_along_voice.cache import Cache, cache_key
from read_along_voice.config import Config, validate
from read_along_voice.server import create_app
from read_along_voice.words import tokenize

from .conftest import FakeEngine

BASE = "http://127.0.0.1:8123"
TOKEN = "correct-horse-battery-staple-123"


def make(tmp_path, engine=None, **settings):
    settings.setdefault("default_format", "wav")  # no ffmpeg needed in tests
    config = validate(Config(cache_dir=str(tmp_path / "cache"), base_dir=tmp_path, **settings))
    engine = engine or FakeEngine()
    return TestClient(create_app(config, engine), base_url=BASE), engine


@pytest.fixture
def client(tmp_path):
    return make(tmp_path)[0]


def speak(client, **body):
    return client.post("/speak", json=body)


# ---- the happy path ----


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["auth_required"] is False
    assert r.headers["x-content-type-options"] == "nosniff"


def test_voices(client):
    data = client.get("/voices").json()
    assert data["default"] == "af_heart"
    ids = [v["id"] for v in data["voices"]]
    assert "af_heart" in ids and "bm_george" in ids
    by_id = {v["id"]: v for v in data["voices"]}
    assert by_id["af_heart"]["timings"] == "model" and by_id["af_heart"]["lang"] == "en-US"
    assert by_id["ef_dora"]["timings"] == "estimated"


def test_speak_returns_one_timing_per_word_and_playable_audio(client):
    text = "It cost $5.50 — don't you think? “Well,” said Dr. Smith.\n\nA second paragraph."
    r = speak(client, text=text)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [w["text"] for w in data["words"]] == [w.text for w in tokenize(text)]
    assert data["word_count"] == len(data["words"]) == 13
    assert data["voice"] == "af_heart" and data["speed"] == 1.0 and data["format"] == "wav"
    assert data["timings"] == "model" and data["cached"] is False
    assert data["mime"] == "audio/wav"
    starts = [w["start"] for w in data["words"]]
    assert starts == sorted(starts) and starts[0] >= 0
    assert all(w["start"] <= w["end"] <= data["duration"] for w in data["words"])
    assert data["audio_url"] == BASE + data["audio_path"]

    audio = client.get(data["audio_path"])
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert audio.content[:4] == b"RIFF"
    part = client.get(data["audio_path"], headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100


def test_second_identical_request_comes_from_the_cache(tmp_path):
    client, engine = make(tmp_path)
    first = speak(client, text="Hello there. How are you?").json()
    calls = len(engine.calls)
    second = speak(client, text="Hello there. How are you?").json()
    assert second["cached"] is True and len(engine.calls) == calls
    assert second["words"] == first["words"] and second["audio_path"] == first["audio_path"]
    other = speak(client, text="Hello there. How are you?", speed=1.5).json()
    assert other["cached"] is False and other["audio_path"] != first["audio_path"]


def test_base64_audio(client):
    data = speak(client, text="Hello there.", audio="base64").json()
    raw = base64.b64decode(data["audio_base64"])
    assert raw[:4] == b"RIFF"
    import io

    with wave.open(io.BytesIO(raw)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(data["duration"], abs=0.01)


def test_voice_speed_and_defaults(tmp_path):
    client, engine = make(tmp_path, default_voice="bm_george", default_speed=1.25)
    data = speak(client, text="Hello.").json()
    assert data["voice"] == "bm_george" and data["speed"] == 1.25
    assert engine.calls[-1][1:] == ("bm_george", 1.25)
    data = speak(client, text="Hello.", voice="af_bella", speed=0.5).json()
    assert engine.calls[-1][1:] == ("af_bella", 0.5)


def test_other_languages_say_that_timings_are_estimated(tmp_path):
    client, _ = make(tmp_path, engine=FakeEngine("none"))
    data = speak(client, text="Hola, ¿qué tal estás hoy?", voice="ef_dora").json()
    assert data["timings"] == "estimated"
    assert "estimated" in data["timings_note"] and "Spanish" in data["timings_note"]
    assert data["word_count"] == 5


def test_m4a_with_ffmpeg(tmp_path):
    import shutil

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is not installed")
    client, _ = make(tmp_path)
    data = speak(client, text="Hello there.", format="m4a").json()
    audio = client.get(data["audio_path"])
    assert audio.headers["content-type"] == "audio/mp4" and audio.content[4:8] == b"ftyp"


def test_missing_ffmpeg_says_how_to_fix_it(tmp_path):
    client, _ = make(tmp_path, ffmpeg="no-such-ffmpeg-program")
    r = speak(client, text="Hello there.", format="mp3")
    assert r.status_code == 503 and r.json()["error"] == "cannot_speak"
    assert "brew install ffmpeg" in r.json()["message"] and '"format": "wav"' in r.json()["message"]


# ---- bad input ----


@pytest.mark.parametrize(
    "body, status, code, fix",
    [
        ({}, 400, "text_missing", '{"text": "Hello there."}'),
        ({"text": 5}, 400, "text_missing", "must be a string"),
        ({"text": None}, 400, "text_missing", "must be a string"),
        ({"text": ""}, 400, "no_words", "letters or digits"),
        ({"text": " … — !!! "}, 400, "no_words", "letters or digits"),
        ({"text": "a\u0000b"}, 400, "bad_text", "NUL"),
        ({"text": "Hi", "voice": "bob"}, 400, "unknown_voice", "GET /voices"),
        ({"text": "Hi", "voice": "../../etc/passwd"}, 400, "unknown_voice", "GET /voices"),
        ({"text": "Hi", "voice": "af_heart,af_bella"}, 400, "unknown_voice", "GET /voices"),
        ({"text": "Hi", "voice": "/tmp/evil.pt"}, 400, "unknown_voice", "GET /voices"),
        ({"text": "Hi", "voice": ["af_heart"]}, 400, "unknown_voice", "GET /voices"),
        ({"text": "Hi", "speed": 0}, 400, "bad_speed", "from 0.5 to 2.0"),
        ({"text": "Hi", "speed": 5}, 400, "bad_speed", "from 0.5 to 2.0"),
        ({"text": "Hi", "speed": "fast"}, 400, "bad_speed", "from 0.5 to 2.0"),
        ({"text": "Hi", "speed": True}, 400, "bad_speed", "from 0.5 to 2.0"),
        ({"text": "Hi", "format": "ogg"}, 400, "bad_format", '"m4a", "mp3" or "wav"'),
        ({"text": "Hi", "format": "wav; rm -rf /"}, 400, "bad_format", '"m4a", "mp3" or "wav"'),
        ({"text": "Hi", "format": "../wav"}, 400, "bad_format", '"m4a", "mp3" or "wav"'),
        ({"text": "Hi", "audio": "file"}, 400, "bad_audio", '"url"'),
    ],
    ids=lambda v: json.dumps(v)[:40] if isinstance(v, dict) else None,
)
def test_bad_input_is_refused_with_a_fix(tmp_path, body, status, code, fix):
    client, engine = make(tmp_path)
    r = speak(client, **body)
    assert r.status_code == status, r.text
    assert r.json()["error"] == code
    assert fix in r.json()["message"]
    assert engine.calls == []


def test_not_json(client):
    r = client.post("/speak", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"] == "bad_json"
    r = client.post("/speak", content=b'["a list"]', headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"] == "bad_json"
    r = client.post("/speak", content=b"\xff\xfe", headers={"Content-Type": "application/json"})
    assert r.status_code == 400 and r.json()["error"] == "bad_json"


def test_wrong_content_type_is_refused(client):
    # A plain form post is the one kind of cross-site request a browser sends without asking first.
    r = client.post("/speak", content=b'{"text": "Hi"}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 415 and "application/json" in r.json()["message"]
    r = client.post("/speak", data={"text": "Hi"})
    assert r.status_code == 415


def test_wrong_method_and_unknown_path(client):
    r = client.get("/speak")
    assert r.status_code == 405 and "POST" in r.json()["message"]
    r = client.get("/nothing")
    assert r.status_code == 404 and r.json()["error"] == "not_found"


# ---- limits ----


def test_text_length_limit(tmp_path):
    client, engine = make(tmp_path, max_text_chars=50)
    assert speak(client, text="a" * 50).status_code == 200
    r = speak(client, text="a" * 51)
    assert r.status_code == 413 and r.json()["error"] == "text_too_long"
    assert "51 characters" in r.json()["message"] and "max_text_chars" in r.json()["message"]
    assert len(engine.calls) == 1


def test_request_size_limit(tmp_path):
    client, engine = make(tmp_path, max_text_chars=1000, max_request_bytes=2048)
    body = json.dumps({"text": "hi", "padding": "x" * 5000}).encode()
    r = client.post("/speak", content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"] == "request_too_large"
    assert "max_request_bytes" in r.json()["message"]

    def chunks():  # no Content-Length: the server has to count
        for _ in range(50):
            yield b"x" * 100

    r = client.post("/speak", content=chunks(), headers={"Content-Type": "application/json"})
    assert r.status_code == 413
    assert engine.calls == []


def test_busy_when_too_many_wait(tmp_path):
    import threading

    gate, entered = threading.Event(), threading.Event()

    class Slow(FakeEngine):
        def speak(self, text, voice, speed):
            entered.set()
            gate.wait(5)
            return super().speak(text, voice, speed)

    client, _ = make(tmp_path, engine=Slow(), max_waiting=0)
    results = {}
    worker = threading.Thread(target=lambda: results.update(first=speak(client, text="One.")))
    worker.start()
    assert entered.wait(5)
    r = speak(client, text="Two.")
    assert r.status_code == 503 and r.json()["error"] == "busy" and r.headers["retry-after"] == "5"
    gate.set()
    worker.join(5)
    assert results["first"].status_code == 200
    assert speak(client, text="Two.").status_code == 200  # the slot is free again


def test_model_failure_does_not_leak_the_text(tmp_path, caplog):
    class Broken(FakeEngine):
        def speak(self, text, voice, speed):
            raise RuntimeError("boom: " + text)

    client, _ = make(tmp_path, engine=Broken())
    r = speak(client, text="my secret diary entry")
    assert r.status_code == 500 and r.json()["error"] == "speech_failed"
    assert "secret" not in r.text and "secret" not in caplog.text


def test_text_is_not_logged_by_default(tmp_path, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="read_along_voice")
    client, _ = make(tmp_path)
    assert speak(client, text="my secret diary entry").status_code == 200
    assert "spoke 21 characters, 4 words" in caplog.text
    assert "secret" not in caplog.text and "diary" not in caplog.text

    caplog.clear()
    client, _ = make(tmp_path / "b", log_text=True)
    speak(client, text="my secret diary entry")
    assert "secret diary" in caplog.text


# ---- the token ----


def test_token_is_required_when_set(tmp_path):
    client, engine = make(tmp_path, api_token=TOKEN)
    assert client.get("/health").json()["auth_required"] is True  # health stays open
    for r in (speak(client, text="Hi"), client.get("/voices")):
        assert r.status_code == 401 and r.json()["error"] == "token_required"
        assert "Authorization: Bearer" in r.json()["message"]
        assert r.headers["www-authenticate"] == "Bearer"
    for bad in ("Bearer wrong", "Bearer ", "Basic " + TOKEN, TOKEN, "Bearer " + TOKEN + "x"):
        assert client.post("/speak", json={"text": "Hi"}, headers={"Authorization": bad}).status_code == 401
    assert engine.calls == []
    good = {"Authorization": "Bearer " + TOKEN}
    assert client.get("/voices", headers=good).status_code == 200
    r = client.post("/speak", json={"text": "Hi there."}, headers=good)
    assert r.status_code == 200


def test_audio_links_are_signed_when_a_token_is_set(tmp_path):
    client, _ = make(tmp_path, api_token=TOKEN)
    data = client.post("/speak", json={"text": "Hi there."}, headers={"Authorization": "Bearer " + TOKEN}).json()
    assert "?sig=" in data["audio_path"] and TOKEN not in data["audio_path"]
    assert client.get(data["audio_path"]).status_code == 200  # an <audio> element cannot send a header
    bare = data["audio_path"].split("?")[0]
    assert client.get(bare).status_code == 401
    assert client.get(bare + "?sig=" + "0" * 40).status_code == 401
    assert client.get(bare, headers={"Authorization": "Bearer " + TOKEN}).status_code == 200


def test_reachable_host_with_token_serves_any_host_name(tmp_path):
    client, _ = make(tmp_path, host="0.0.0.0", api_token=TOKEN)
    r = client.get("/health", headers={"Host": "my-mac.local:8123"})
    assert r.status_code == 200


# ---- browsers: CORS, origins, host names ----


def preflight(client, origin, method="POST"):
    return client.options(
        "/speak",
        headers={"Origin": origin, "Access-Control-Request-Method": method, "Access-Control-Request-Headers": "content-type"},
    )


@pytest.mark.parametrize("origin", ["http://localhost:5173", "http://127.0.0.1:8000", "http://localhost", "http://[::1]:3000"])
def test_local_pages_are_allowed(client, origin):
    r = preflight(client, origin)
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    r = client.post("/speak", json={"text": "Hi there."}, headers={"Origin": origin})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    assert "access-control-allow-credentials" not in r.headers


@pytest.mark.parametrize(
    "origin",
    ["https://evil.example", "http://localhost.evil.example", "http://localhost:80.evil.example", "https://localhost:8000", "null"],
)
def test_other_sites_are_refused(tmp_path, origin):
    client, engine = make(tmp_path)
    r = preflight(client, origin)
    assert "access-control-allow-origin" not in r.headers
    r = client.post("/speak", json={"text": "Hi there."}, headers={"Origin": origin})
    assert r.status_code == 403 and r.json()["error"] == "origin_not_allowed"
    assert "access-control-allow-origin" not in r.headers
    assert engine.calls == []
    assert client.get("/voices", headers={"Origin": origin}).status_code == 403


def test_refusal_names_the_setting_to_change(client):
    r = client.post("/speak", json={"text": "Hi"}, headers={"Origin": "https://my-site.example"})
    assert '"https://my-site.example"' in r.json()["message"] and "allowed_origins" in r.json()["message"]


def test_a_configured_site_is_allowed_and_errors_stay_readable(tmp_path):
    client, _ = make(tmp_path, allowed_origins=["https://my-site.example"], api_token=TOKEN)
    origin = {"Origin": "https://my-site.example"}
    assert preflight(client, "https://my-site.example").headers["access-control-allow-origin"] == "https://my-site.example"
    r = client.post("/speak", json={"text": "Hi"}, headers=origin)
    assert r.status_code == 401  # and the page can read why:
    assert r.headers["access-control-allow-origin"] == "https://my-site.example"
    assert client.post("/speak", json={"text": "Hi"}, headers={"Origin": "http://localhost:3000"}).status_code == 403


def test_same_origin_pages_work(client):
    r = client.post("/speak", json={"text": "Hi there."}, headers={"Origin": BASE})
    assert r.status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8123", "127.0.0.1.evil.example", "192.168.1.5:8123", ""])
def test_unknown_host_names_are_refused(tmp_path, host):
    """Stops a hostile page from reaching the server through its own domain name (DNS rebinding)."""
    client, engine = make(tmp_path)
    r = client.post("/speak", json={"text": "Hi there."}, headers={"Host": host})
    assert r.status_code == 421 and r.json()["error"] == "bad_host"
    assert client.get("/health", headers={"Host": host}).status_code == 421
    assert engine.calls == []


@pytest.mark.parametrize("host", ["localhost:8123", "127.0.0.1", "[::1]:8123", "LOCALHOST:9"])
def test_local_host_names_are_accepted(client, host):
    assert client.get("/health", headers={"Host": host}).status_code == 200


# ---- audio files and the cache ----


@pytest.mark.parametrize(
    "name",
    [
        "..%2F..%2Fconfig.toml",
        "%2e%2e%2fsecret.wav",
        "....//....//etc/passwd",
        "a.wav",
        "0" * 64 + ".json",
        "0" * 64 + ".wav.json",
        "0" * 64 + ".exe",
        "0" * 63 + ".wav",
        "G" * 64 + ".wav",
        "0" * 64 + ".wav%00.txt",
        "0" * 64,
    ],
)
def test_audio_urls_cannot_reach_other_files(tmp_path, name):
    client, _ = make(tmp_path)
    (tmp_path / "secret.wav").write_bytes(b"RIFFsecret")
    (tmp_path / "cache" / ("0" * 64 + ".json")).write_text('{"words": []}')
    r = client.get("/audio/" + name)
    assert r.status_code == 404
    assert b"secret" not in r.content and b"words" not in r.content


def test_cache_file_names_are_hashes_only(tmp_path):
    client, _ = make(tmp_path)
    speak(client, text="../../etc/passwd and my secret words", voice="af_heart")
    import re

    names = sorted(p.name for p in (tmp_path / "cache").iterdir())
    assert len(names) == 2
    assert all(re.fullmatch(r"[0-9a-f]{64}\.(wav|json)", n) for n in names)


def test_cache_key_depends_on_everything():
    keys = {
        cache_key("a", "af_heart", 1.0, "m4a"),
        cache_key("b", "af_heart", 1.0, "m4a"),
        cache_key("a", "af_bella", 1.0, "m4a"),
        cache_key("a", "af_heart", 1.25, "m4a"),
        cache_key("a", "af_heart", 1.0, "mp3"),
    }
    assert len(keys) == 5
    assert cache_key("a", "af_heart", 1, "m4a") == cache_key("a", "af_heart", 1.0, "m4a")


def test_cache_is_trimmed_to_its_size_cap_oldest_first(tmp_path):
    import os

    cache = Cache(tmp_path / "c", max_bytes=2500)
    keys = [cache_key(str(n), "af_heart", 1.0, "wav") for n in range(5)]
    for n, key in enumerate(keys):
        cache.audio_path(key, "wav").write_bytes(b"x" * 900)
        cache.put(key, "wav", {"words": [], "duration": 0})
        for p in (cache.audio_path(key, "wav"), cache.meta_path(key)):
            os.utime(p, (1000 + n, 1000 + n))
    cache.trim()
    assert cache.size() <= 2500
    assert cache.get(keys[0], "wav") is None and cache.get(keys[1], "wav") is None
    assert cache.get(keys[4], "wav") is not None
    # A cache smaller than one entry still returns the entry just made.
    tiny = Cache(tmp_path / "t", max_bytes=10)
    tiny.audio_path(keys[0], "wav").write_bytes(b"x" * 900)
    tiny.put(keys[0], "wav", {"words": [], "duration": 0})
    assert tiny.get(keys[0], "wav") is not None
    tiny.audio_path(keys[1], "wav").write_bytes(b"x" * 900)
    tiny.put(keys[1], "wav", {"words": [], "duration": 0})
    assert tiny.get(keys[0], "wav") is None and tiny.get(keys[1], "wav") is not None


def test_cache_folder_is_private(tmp_path):
    import os
    import stat

    make(tmp_path)
    if os.name == "posix":
        assert stat.S_IMODE((tmp_path / "cache").stat().st_mode) == 0o700


def test_a_damaged_cache_entry_is_simply_made_again(tmp_path):
    client, engine = make(tmp_path)
    first = speak(client, text="Hello there.").json()
    for p in (tmp_path / "cache").glob("*.json"):
        p.write_text("{broken")
    again = speak(client, text="Hello there.").json()
    assert again["cached"] is False and again["words"] == first["words"]


# ---- the demo page ----


def test_demo_page_is_served_with_a_strict_policy(client):
    r = client.get("/demo/")
    assert r.status_code == 200 and "<read-along" in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src 'self'" in csp
    assert client.get("/", follow_redirects=False).headers["location"] == "/demo/"
    assert client.get("/demo/..%2f..%2fpyproject.toml").status_code == 404


def test_demo_can_be_turned_off(tmp_path):
    client, _ = make(tmp_path, serve_demo=False)
    assert client.get("/demo/").status_code == 404
    assert client.get("/").json()["name"] == "read-along-voice"


def test_no_interactive_docs_that_load_from_a_cdn(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
