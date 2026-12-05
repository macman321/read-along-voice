"""The command line, with the model replaced by a fake."""

import json
import socket

import pytest

from read_along_voice import cli
from read_along_voice.words import tokenize

from .conftest import FakeEngine


@pytest.fixture(autouse=True)
def no_model(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_engine", lambda config: FakeEngine())
    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    monkeypatch.delenv("READ_ALONG_VOICE_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)


def test_speak_into_a_folder(tmp_path, capsys):
    text = "Hello there.\n\nIt cost $5 — really!"
    (tmp_path / "input.txt").write_text(text, encoding="utf-8")
    assert cli.main(["speak", "input.txt", "-o", "out/", "--format", "wav"]) == 0
    data = json.loads((tmp_path / "out" / "input.json").read_text(encoding="utf-8"))
    assert (tmp_path / "out" / "input.wav").read_bytes()[:4] == b"RIFF"
    assert data["src"] == "input.wav" and data["text"] == text
    assert [w["text"] for w in data["words"]] == [w.text for w in tokenize(text)]
    assert "6 words" in capsys.readouterr().out


def test_speak_to_a_name(tmp_path):
    (tmp_path / "input.txt").write_text("Hello there.", encoding="utf-8")
    assert cli.main(["speak", "input.txt", "-o", "result", "--format", "wav", "--voice", "bm_george", "--speed", "1.5"]) == 0
    data = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert (tmp_path / "result.wav").exists()
    assert data["voice"] == "bm_george" and data["speed"] == 1.5


@pytest.mark.parametrize(
    "arguments, message",
    [
        (["speak", "missing.txt"], "File not found"),
        (["speak", "input.txt", "--voice", "bob"], "read-along-voice voices"),
        (["speak", "input.txt", "--speed", "7"], "from 0.5 to 2.0"),
        (["speak", "empty.txt", "--format", "wav"], "no words"),
        (["speak", "input.txt", "--config", "nope.toml"], "cp config.example.toml config.toml"),
    ],
)
def test_mistakes_say_how_to_fix_them(tmp_path, capsys, arguments, message):
    (tmp_path / "input.txt").write_text("Hello there.", encoding="utf-8")
    (tmp_path / "empty.txt").write_text("...", encoding="utf-8")
    assert cli.main(arguments) != 0
    assert message in capsys.readouterr().err


def test_voices_lists_them(capsys):
    assert cli.main(["voices"]) == 0
    out = capsys.readouterr().out
    assert "af_heart" in out and "British English" in out and "estimated" in out


def test_a_port_in_use_is_explained_with_a_free_one(capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)
        port = taken.getsockname()[1]
        assert cli.main(["serve", "--port", str(port), "--no-preload"]) == 2
    err = capsys.readouterr().err
    assert f"Port {port} is already in use" in err and "./run.sh --port " in err and "config.toml" in err


def test_serve_refuses_a_reachable_host_without_a_token(capsys):
    assert cli.main(["serve", "--host", "0.0.0.0", "--no-preload"]) == 2
    assert "Refusing to start" in capsys.readouterr().err
