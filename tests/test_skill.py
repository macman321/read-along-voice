"""The agent skill in openclaw-skill/: its header, the copies at the repository root, the text
cleaning, the secrets check, the page, and the helper script against a stand-in server."""

from __future__ import annotations

import importlib.util
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from read_along_voice.words import tokenize

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "openclaw-skill"
HELPER = SKILL / "scripts" / "read-aloud.sh"


def _load(name: str, path: Path):
    sys.dont_write_bytecode = True  # no __pycache__ inside the skill folder
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ra = _load("read_aloud_skill", SKILL / "scripts" / "read_aloud.py")
sync = _load("sync_skill", ROOT / "scripts" / "sync_skill.py")
needs_bash = pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="needs bash")


# ---- the files -----------------------------------------------------------------------------


def test_skill_header():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    header = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert header, "SKILL.md must start with a --- header"
    fields = {}
    for line in header.group(1).split("\n"):
        key, _, value = line.partition(":")
        assert value and not line[0].isspace(), f'every header line is "key: value" on one line: {line}'
        fields[key] = value.strip()
    assert list(fields) == ["name", "description", "version", "homepage", "metadata", "permissions"]
    # The whole header must be valid YAML (ClawHub and OpenClaw parse it as YAML first): a plain scalar
    # with ": " inside it is not, so the description is quoted.
    yaml = pytest.importorskip("yaml")
    parsed = yaml.safe_load(header.group(1))
    assert parsed["name"] == "read-aloud"
    assert 20 < len(parsed["description"]) < 160
    assert parsed["version"] == "0.1.4"
    assert parsed["homepage"] == "https://github.com/macman321/read-along-voice"
    openclaw = json.loads(fields["metadata"])["openclaw"]
    assert parsed["metadata"]["openclaw"] == openclaw, "the metadata line is the same as YAML and as JSON"
    assert openclaw["emoji"]
    assert openclaw["requires"]["bins"] == ["uv", "ffmpeg", "curl"]
    assert openclaw["os"] == ["darwin", "linux"]
    # The declared tool scope: what it runs, where it talks, what it writes, what it leaves running.
    scope = parsed["permissions"]
    assert [entry.split(":")[0] for entry in scope] == ["shell", "network", "files", "processes", "environment"]
    assert all(tool in scope[0] for tool in ("uv", "ffmpeg", "curl"))
    assert "127.0.0.1" in scope[1] and "only new files" in scope[2] and "read-aloud.sh stop" in scope[3]


def test_every_local_path_in_the_skill_is_bundled_or_a_placeholder():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    for path in set(re.findall(r"\{baseDir\}/([\w./-]+)", text)):
        assert (SKILL / path).is_file(), f"{{baseDir}}/{path} is not in the skill folder"
    # Any other relative path would be a file that is not bundled with the skill.
    for path in re.findall(r"(?<![\w{}~/:.<-])([A-Za-z_][\w-]*/[\w./-]+\.\w+)", text):
        assert path.startswith("scripts/") and (SKILL / path).is_file(), f"{path} is not in the skill folder"


def test_no_sudo_in_the_skill():
    for path in [SKILL / "SKILL.md", *sorted((SKILL / "scripts").iterdir())]:
        assert not re.search(r"\bsudo\b", path.read_text(encoding="utf-8")), path


def test_root_copies_match_the_skill_folder():
    assert sync.drift() == [], "run: python scripts/sync_skill.py"
    copied = {to for _, to in sync.COPIES}
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "SKILL.md" in copied
    assert {f"scripts/{name}" for name in re.findall(r"\{baseDir\}/scripts/([\w.-]+)", text)} <= copied
    assert {f"scripts/{p.name}" for p in (SKILL / "scripts").iterdir() if p.is_file()} <= copied, "a helper is not copied to the root"


def test_sync_check_notices_a_changed_copy(tmp_path):
    for source, to in sync.COPIES:
        for path in (source, to):
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, tmp_path / path)
    assert sync.drift(tmp_path) == []
    (tmp_path / "SKILL.md").write_text("changed", encoding="utf-8")
    (tmp_path / "scripts" / "read-aloud.sh").unlink()
    assert sync.drift(tmp_path) == ["SKILL.md", "scripts/read-aloud.sh"]


@needs_bash
def test_helper_is_careful_shell():
    subprocess.run(["bash", "-n", str(HELPER)], check=True)
    text = HELPER.read_text(encoding="utf-8")
    assert re.search(r"^set -euo pipefail$", text, re.M)
    assert re.search(r"^set -o noclobber$", text, re.M), "> must never replace an existing file"
    assert "last-audio" not in text and "--list-audio" not in text and "^AUDIO: " in text
    assert re.search(r'^COMMIT="[0-9a-f]{40}"$', text, re.M)
    assert not re.search(r"\beval\b|\bpkill\b|\bkillall\b|0\.0\.0\.0", text)
    assert "--host 127.0.0.1" in text


def test_every_voice_named_in_the_skill_exists():
    from read_along_voice.voices import is_known_voice

    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([abefhip][fm]_[a-z]+)`", text))
    assert len(named) >= 10
    assert [v for v in named if not is_known_voice(v)] == []


# ---- text cleaning -------------------------------------------------------------------------

TRICKY = """\
---
title: Front matter
tags: [a, b]
---

# Getting **started** with `uv`

Read the [install guide](https://docs.astral.sh/uv/getting-started/ "Guide") first, or see
https://www.example.com/path?x=1. An image: ![diagram](img/d.png) and a footnote[^1].

Setext title
============

- First item with *emphasis*
- Second item, a `snake_case_name` and 2 * 3 * 4
  wrapped onto a second line
1. Numbered item!

```bash
rm -rf /   # never spoken
```

~~~
another
~~~

| Name | Value |
| ---- | ----- |
| a    | 1     |

> A quote with __bold__ and _italics_ &amp; an entity.<br>Next line.

Contact <me@example.org> or <https://example.org/x>.

<!-- hidden
comment -->
<div class="x">Inline <b>HTML</b> stays as words.</div>

---

[^1]: The footnote text.
[ref]: https://example.com
Last paragraph with a [reference link][ref] and escaped \\*stars\\*.
"""


def test_tricky_markdown_becomes_text_for_listening():
    text, notes = ra.clean_markdown(TRICKY)
    assert text.split("\n\n") == [
        "Getting started with uv.",
        "Read the install guide first, or see example.com. An image: and a footnote.",
        "Setext title.",
        "First item with emphasis. Second item, a snake_case_name and 2 * 3 * 4 wrapped onto a second line. Numbered item!",
        "Code example omitted.",
        "Table omitted.",
        "A quote with bold and italics & an entity. Next line.",
        "Contact me@example.org or example.org.",
        "Inline HTML stays as words.",
        "Last paragraph with a reference link and escaped *stars*.",
    ]
    assert notes == {"code_blocks": 2, "tables": 1, "links": 2}
    assert ra.describe(notes) == "2 code examples left out, 1 table left out, 2 web addresses shortened to the site name"


@pytest.mark.parametrize(
    "markdown, spoken",
    [
        ("# Title", "Title."),
        ("## Is it done?", "Is it done?"),
        ("### Trailing hashes ###", "Trailing hashes."),
        ("Title\n-----\n\nBody", "Title.\n\nBody"),
        ("Para one\nstill para one\n\nPara two", "Para one still para one\n\nPara two"),
        ("[text](https://a.example/b_(c))", "text"),
        ("[https://a.example/long/path](https://a.example/long/path)", "a.example"),
        ("See (https://a.example/x).", "See (a.example)."),
        ("Visit www.example.com/now!", "Visit example.com!"),
        ("Use `a * b` and `x_y_z`.", "Use a * b and x_y_z."),
        ("Open **<http://127.0.0.1:8123/demo/>** or `http://localhost:5173/app`.", "Open 127.0.0.1 or localhost."),
        ("a **b** __c__ *d* _e_ ~~f~~ ***g***", "a b c d e f g"),
        ("file_name_here and 3 * 4 * 5 and a*b", "file_name_here and 3 * 4 * 5 and a*b"),
        ("- [ ] todo\n- [x] done", "todo. done."),
        ("Things:\n* one\n* two\n\nAfter", "Things: one. two.\n\nAfter"),
        ("1) first\n2) second.", "first. second."),
        ("> quoted\n> text", "quoted text"),
        ("Before\n\n```\ncode\n```\n\n```js\nmore\n```\n\nAfter", "Before\n\nCode example omitted.\n\nAfter"),
        ("```\nnever closed", "Code example omitted."),
        ("<pre>\nx = 1\n</pre>\nAfter", "Code example omitted.\n\nAfter"),
        ("a | b\n--- | ---\n1 | 2\nAfter the table", "Table omitted.\n\nAfter the table"),
        ("Not a table: a | b", "Not a table: a | b"),
        ("One\n\n***\n\nTwo\n\n- - -\n\nThree", "One\n\nTwo\n\nThree"),
        ("AT&amp;T &lt;b&gt; &copy;", "AT&T <b> ©"),
        ("<script>alert(1)</script>Text <span>here</span>", "Text here"),
        ("![only an image](a.png)", ""),
        ("Costs $5.50 — “really”, 3 < 4.", "Costs $5.50 — “really”, 3 < 4."),
        ("﻿# With a byte order mark\r\n\r\nWindows line ends\r\n", "With a byte order mark.\n\nWindows line ends"),
    ],
)
def test_markdown_cases(markdown, spoken):
    assert ra.clean_markdown(markdown)[0] == spoken


def test_plain_text_is_only_tidied():
    text, notes = ra.clean_plain("A line\nwrapped *as is*.\n\n\n# not a heading https://www.example.com/a/b\r\n")
    assert text == "A line wrapped *as is*.\n\n# not a heading example.com"
    assert notes["links"] == 1


def test_cleaning_never_leaves_markup_that_would_be_spoken():
    text, _ = ra.clean_markdown((ROOT / "README.md").read_text(encoding="utf-8"))
    assert "```" not in text and "](" not in text and "http" not in text and "|---" not in text.replace(" ", "")
    assert not re.search(r"^#", text, re.M)
    assert len(tokenize(text)) > 1500


# ---- secrets -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line, kind",
    [
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "private key"),
        ("key is sk-proj-" + "a1B2" * 8, "API key"),
        ("ghp_" + "a1B2c3" * 6, "GitHub token"),
        ("xoxb-1234567890-abcdefghij", "Slack token"),
        ("AKIA" + "ABCDEFGH12345678", "AWS access key"),
        ("Authorization: Bearer " + "abc123" * 5, "bearer token"),
        ('password = "hunter2hunter2"', "password or key"),
        ("API_KEY: 9f8e7d6c5b4a", "password or key"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc", "JWT"),
    ],
)
def test_secrets_are_noticed_and_never_echoed(line, kind):
    found = ra.find_secrets("An ordinary first line.\n" + line)
    assert len(found) == 1 and kind in found[0] and "(line 2)" in found[0]
    assert line not in found[0]


def test_ordinary_prose_is_not_called_a_secret():
    prose = (
        "Choose a strong password: at least twelve characters.\nThe token is counted per word. "
        "A secret = something you keep.\nSkiing is fun. It cost $5.50 on 2026-01-02.\n" + (ROOT / "README.md").read_text(encoding="utf-8")
    )
    assert ra.find_secrets(prose) == []


# ---- helpers -------------------------------------------------------------------------------


def test_long_text_is_cut_at_paragraphs_then_sentences():
    text = "\n\n".join(["One two three. Four five six.", "Seven " * 30 + "end.", "Short."])
    parts = ra.split_text(text, 80)
    assert all(len(p) <= 80 for p in parts) and len(parts) > 3
    assert " ".join(" ".join(parts).split()) == " ".join(text.split())
    assert ra.split_text("Fits.", 80) == ["Fits."]


def test_only_this_computer_is_accepted_as_the_server():
    assert ra.local_server("http://127.0.0.1:8123/") == "http://127.0.0.1:8123"
    assert ra.local_server("http://[::1]:8123") == "http://[::1]:8123"
    assert ra.local_server("http://localhost:8123") == "http://localhost:8123"
    for address in (
        "http://example.com:8123", "https://127.0.0.1:8123", "http://127.0.0.1.example.com", "http://192.168.1.20:8123",
        "http://127.0.0.1:8123/x", "http://user:pw@127.0.0.1:8123", "http://127.0.0.1:8123?x=1", "http://127.0.0.1:99999",
        "http://0.0.0.0:8123", "ftp://127.0.0.1:8123",
    ):
        with pytest.raises(ra.Problem):
            ra.local_server(address)


def test_redirects_are_refused_and_the_token_never_leaves(monkeypatch):
    """A local server that answers with a redirect to another host: the helper must not follow it, so the
    Authorization header is never sent anywhere else."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    seen: list[tuple[str, str | None]] = []

    class Target(BaseHTTPRequestHandler):  # stands in for "another computer"
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    # "localhost" is allowed for the server, so redirect to a name that is not: the target's address in
    # another spelling would be followed by plain urllib.
    elsewhere = f"http://127.0.0.2:{target.server_address[1]}/stolen"

    class Redirector(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append(("redirector" + self.path, self.headers.get("Authorization")))
            self.send_response(302); self.send_header("Location", elsewhere); self.send_header("Content-Length", "0"); self.end_headers()

        do_POST = do_GET

    redirector = ThreadingHTTPServer(("127.0.0.1", 0), Redirector)
    for server in (target, redirector):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("READ_ALONG_VOICE_TOKEN", "local-only-token")
        local = f"http://127.0.0.1:{redirector.server_address[1]}"
        for call in (lambda: ra._call(local, "/health"), lambda: ra._call(local, "/speak", {"text": "hi"})):
            with pytest.raises(ra.Problem, match="redirect"):
                call()
        assert seen == [("redirector/health", "Bearer local-only-token"), ("redirector/speak", "Bearer local-only-token")]
        # Never sent to another host, even when asked directly.
        with pytest.raises(ra.Problem):
            ra._call("http://example.com", "/health")
        with pytest.raises(ra.Problem):
            ra._call(local, "@example.com/health")
    finally:
        target.shutdown(); redirector.shutdown()


def test_names_are_safe_and_nothing_is_overwritten(tmp_path):
    assert ra.safe_name("../../etc/My notes (v2).final") == "etc-My-notes-v2-.final"
    assert ra.safe_name("///") == "speech"
    assert ra.free_base(tmp_path, "a") == tmp_path / "a"
    (tmp_path / "a.m4a").write_bytes(b"x")
    (tmp_path / "a-2.json").write_text("{}")
    assert ra.free_base(tmp_path, "a") == tmp_path / "a-3"


def test_multipart_names_check_every_part(tmp_path):
    # Only a later part's file, or the first part's .json / .html, is there: the name is still taken.
    for taken in ("b-3.m4a", "b-1.json", "b-4.html", "b-4.json", "b.json"):
        folder = tmp_path / taken
        folder.mkdir()
        (folder / taken).write_text("keep me")
        assert ra.free_base(folder, "b", parts=4) == folder / "b-2", taken
        assert (folder / taken).read_text() == "keep me"
    # A file from a later part beyond this run's count does not matter.
    (tmp_path / "c-9.m4a").write_text("x")
    assert ra.free_base(tmp_path, "c", parts=2) == tmp_path / "c"


def test_files_are_created_exclusively(tmp_path):
    target = tmp_path / "x.m4a"
    ra.write_new(target, b"one")
    with pytest.raises(ra.Problem, match="not overwritten"):
        ra.write_new(target, b"two")
    assert target.read_bytes() == b"one"
    link = tmp_path / "link.json"
    link.symlink_to(tmp_path / "elsewhere.json")  # a dangling link is not followed either
    with pytest.raises(ra.Problem):
        ra.write_new(link, b"{}")
    assert not (tmp_path / "elsewhere.json").exists()
    # A symlink to a real file: the file it points to is left exactly as it was.
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    (tmp_path / "to-victim.m4a").symlink_to(victim)
    with pytest.raises(ra.Problem, match="not overwritten"):
        ra.write_new(tmp_path / "to-victim.m4a", b"audio")
    assert victim.read_text() == "keep me"


def test_there_is_no_option_to_write_outside_the_output_folder(capsys):
    # The old hidden --list-audio option is gone; say prints AUDIO: lines instead of writing a list file.
    with pytest.raises(SystemExit):
        ra.main(["say", "-", "--server", "http://127.0.0.1:9", "--list-audio", "/tmp/x"])
    assert "--list-audio" not in (ROOT / "openclaw-skill" / "scripts" / "read-aloud.sh").read_text()


def test_page_never_follows_a_symlink(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "a.json").write_text("{}")
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    (tmp_path / "file-link.json").symlink_to(real / "a.json")
    for target in (tmp_path / "link" / "a.json", tmp_path / "file-link.json"):
        with pytest.raises(ra.Problem, match="symlink"):
            ra.cmd_page(argparse.Namespace(json=str(target), component=str(tmp_path / "c.js"), title=None))
    assert sorted(p.name for p in real.iterdir()) == ["a.json"]


def test_output_folder_through_a_symlink_is_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real, target_is_directory=True)
    for value in (tmp_path / "link", tmp_path / "link" / "sub"):
        with pytest.raises(ra.Problem, match="is a symlink"):
            ra.output_folder(str(value))
    assert list(real.iterdir()) == []
    made = ra.output_folder(str(tmp_path / "plain" / "sub"))
    assert made.is_dir() and not made.is_symlink()


def test_page_is_self_contained_and_escapes_text():
    component = (ROOT / "demo" / "read-along.js").read_text(encoding="utf-8")
    data = {"text": "Hi </script><script>alert(1)</script> & bye", "src": "a.m4a", "duration": 61.2, "voice": "ef_dora", "timings": "estimated", "lang": "es", "words": [{"text": "Hi", "start": 0.1, "end": 0.2}] * 6}
    page = ra.build_page(data, component, 'A <b>"title"</b>')
    assert page.count("</script>") == 3 and "<script>alert(1)" not in page
    assert "<title>A &lt;b&gt;&quot;title&quot;&lt;/b&gt;</title>" in page and '<html lang="es">' in page
    assert "1 min 01 s · 6 words · voice ef_dora · word timings are estimated" in page
    assert component.strip() in page
    policy = re.search(r'Content-Security-Policy" content="([^"]+)"', page).group(1)
    assert policy.startswith("default-src 'none'; script-src 'sha256-") and "unsafe-inline'; media" in policy and "connect-src" not in policy
    assert "script-src 'unsafe-inline'" not in policy and "http" not in policy
    embedded = json.loads(re.search(r'id="read-aloud-data">(.*?)</script>', page, re.S).group(1))
    assert embedded["text"] == data["text"] and embedded["words"][0] == {"start": 0.1, "end": 0.2}
    # Nothing in the page points at another host (the component's licence comment aside).
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", page.replace(component.strip(), ""))
    with pytest.raises(ra.Problem):
        ra.build_page(data, "x</script>", "t")


# ---- the helper script against a stand-in server ---------------------------------------------

FAKE_SERVER = r'''
import json, os, re, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = int(sys.argv[sys.argv.index("--port") + 1])
assert sys.argv[sys.argv.index("--host") + 1] == "127.0.0.1"
time.sleep(float(os.environ.get("FAKE_START_DELAY", "0")))
if os.environ.get("FAKE_START_FAILS"):
    print("Port is already in use by another program. Start on a free one.", flush=True)
    sys.exit(2)
record = os.environ["FAKE_RECORD"]

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def answer(self, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        if self.path == "/health":
            self.answer({"status": "ok", "max_text_chars": int(os.environ.get("FAKE_MAX", "20000"))})
        elif self.path == "/voices":
            self.answer({"default": "af_heart", "voices": [{"id": "af_heart", "language": "American English", "gender": "female", "timings": "model"}]})
        elif self.path == "/audio/abc123.m4a":
            self.answer(b"FAKE-M4A", "audio/mp4")
        else:
            self.send_error(404)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with open(record, "a") as f:
            f.write(json.dumps(body) + "\n")
        if body.get("voice") == "nope":
            data = json.dumps({"error": "unknown_voice", "message": "Unknown voice 'nope'."}).encode()
            self.send_response(400); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data); return
        words = [w for w in re.findall(r"[^\s—]+—*|—+", body["text"]) if re.search(r"[^\W_]", w)]
        self.answer({"audio_path": "/audio/abc123.m4a", "duration": 0.5 * len(words), "word_count": len(words), "voice": body.get("voice", "af_heart"),
                     "speed": body.get("speed", 1.0), "timings": "model", "words": [{"text": w, "start": 0.5 * i, "end": 0.5 * i + 0.4} for i, w in enumerate(words)]})

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
'''


class Sandbox:
    """A copy of the skill outside the repository (as installed from ClawHub) with a stand-in for the
    downloaded project in its cache folder: run.sh starts a tiny web server instead of the real one."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        shutil.copytree(SKILL, tmp / "skill")
        self.script = tmp / "skill" / "scripts" / "read-aloud.sh"
        self.script.chmod(0o755)
        commit = re.search(r'^COMMIT="([0-9a-f]{40})"$', self.script.read_text(encoding="utf-8"), re.M).group(1)
        self.cache = tmp / "cache"
        app = self.cache / f"app-{commit[:12]}"
        (app / "demo").mkdir(parents=True)
        (app / ".venv" / "bin").mkdir(parents=True)
        (app / ".venv" / "bin" / "python").symlink_to(sys.executable)
        shutil.copyfile(ROOT / "demo" / "read-along.js", app / "demo" / "read-along.js")
        (app / "fake_server.py").write_text(FAKE_SERVER, encoding="utf-8")
        # The real run.sh ends in "exec uv run ... read-along-voice serve"; this one keeps that name on its command line.
        (app / "run.sh").write_text(f'#!/bin/sh\ncd "$(dirname "$0")"\nexec "{sys.executable}" fake_server.py read-along-voice serve "$@"\n', encoding="utf-8")
        (app / "run.sh").chmod(0o755)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        for tool in ("uv", "ffmpeg", "afplay"):
            (bin_dir / tool).write_text('#!/bin/sh\n[ "$(basename "$0")" = afplay ] && { echo "$@" >"$FAKE_PLAYED"; while :; do sleep 0.2; done; }\nexit 0\n', encoding="utf-8")
            (bin_dir / tool).chmod(0o755)
        self.record = tmp / "requests.jsonl"
        self.home = tmp / "home"
        self.home.mkdir()
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(self.home),
            "READ_ALOUD_HOME": str(self.cache),
            "READ_ALOUD_WAIT": "20",
            "FAKE_RECORD": str(self.record),
            "FAKE_PLAYED": str(tmp / "played.txt"),
        }
        for name in ("READ_ALONG_VOICE_TOKEN", "READ_ALOUD_VOLUME", "http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            self.env.pop(name, None)

    def run(self, *args, stdin=None, **env):
        return subprocess.run(["bash", str(self.script), *args], cwd=self.tmp, env={**self.env, **env}, input=stdin, capture_output=True, text=True, timeout=120)

    def port(self) -> int:
        return int((self.cache / "run" / "port").read_text())

    def requests(self) -> list[dict]:
        return [json.loads(line) for line in self.record.read_text().splitlines()] if self.record.exists() else []


@pytest.fixture
def box(tmp_path):
    sandbox = Sandbox(tmp_path)
    yield sandbox
    sandbox.run("stop")


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


@needs_bash
def test_start_status_stop(box):
    assert "not running" in box.run("status").stdout
    assert "was not running" in box.run("stop").stdout

    started = box.run("start")
    assert started.returncode == 0, started.stderr
    port = box.port()
    assert f"Voice server is running: http://127.0.0.1:{port}" in started.stdout
    assert 8123 <= port <= 8143 and _listening(port)
    assert f"running: http://127.0.0.1:{port}" in box.run("status").stdout
    again = box.run("start")
    assert "already running" in again.stdout and box.port() == port

    stopped = box.run("stop")
    assert "Voice server stopped." in stopped.stdout
    assert not _listening(port), "the port is free again"
    assert not (box.cache / "run" / "server.pid").exists()
    assert "not running" in box.run("status").stdout


@needs_bash
def test_start_takes_the_next_port_when_one_is_taken(box):
    assert box.run("start").returncode == 0
    first = box.port()
    # A second copy of the helper with its own state folder must not collide with, or stop, the first.
    other = Sandbox(box.tmp / "other")
    try:
        assert other.run("start").returncode == 0
        assert other.port() > first
        other.run("stop")
        assert _listening(first), "stopping one helper's server leaves the other alone"
    finally:
        other.run("stop")


@needs_bash
def test_state_files_never_follow_a_symlink(box):
    run = box.cache / "run"
    run.mkdir(parents=True)
    victim = box.tmp / "victim.txt"
    victim.write_text("keep me")
    for name in ("server.log", "server.pid", "port", "play.pid"):
        (run / name).symlink_to(victim)
    assert box.run("start").returncode == 0
    assert box.run("say", "-", "--out", "o", "--name", "s", "--play", stdin="Hello.").returncode == 0
    box.run("stop")
    assert victim.read_text() == "keep me"
    assert not any(p.name.startswith("say.") for p in run.iterdir()), "the private temporary folder is removed"

    # A state folder that is itself a symlink is refused.
    shutil.rmtree(run)
    elsewhere = box.tmp / "elsewhere"
    elsewhere.mkdir()
    run.symlink_to(elsewhere)
    refused = box.run("start")
    assert refused.returncode == 1 and "is a symlink" in refused.stderr
    assert list(elsewhere.iterdir()) == []


@needs_bash
def test_stop_leaves_a_process_it_did_not_start_alone(box):
    stranger = subprocess.Popen(["sleep", "30"])
    try:
        (box.cache / "run").mkdir(parents=True)
        (box.cache / "run" / "server.pid").write_text(str(stranger.pid))
        (box.cache / "run" / "play.pid").write_text(str(stranger.pid))
        assert "was not running" in box.run("stop").stdout
        assert stranger.poll() is None, "a process the helper did not start must survive"
    finally:
        stranger.kill()


@needs_bash
def test_slow_and_failed_starts_are_reported(box):
    slow = box.run("start", READ_ALOUD_WAIT="2", FAKE_START_DELAY="6")
    assert slow.returncode == 75 and "still starting" in slow.stdout
    assert "still starting" in box.run("status").stdout
    assert box.run("start").returncode == 0, "a later start waits for the same server instead of starting a second one"
    box.run("stop")

    failed = box.run("start", FAKE_START_FAILS="1")
    assert failed.returncode == 1
    assert "did not start" in failed.stderr and "already in use by another program" in failed.stderr
    assert "not running" in box.run("status").stdout


@needs_bash
def test_say_makes_audio_timings_and_a_page(box):
    note = box.tmp / "My note.md"
    note.write_text("# A note\n\nRead [this](https://example.com/x) — now.\n\n```\ncode\n```\n", encoding="utf-8")
    result = box.run("say", str(note), "--page", "--voice", "af_heart", "--speed", "1.25")
    assert result.returncode == 0, result.stderr
    out = box.home / "Downloads" / "read-aloud"
    assert sorted(p.name for p in out.iterdir()) == ["My-note.html", "My-note.json", "My-note.m4a"]
    assert (out / "My-note.m4a").read_bytes() == b"FAKE-M4A"
    data = json.loads((out / "My-note.json").read_text(encoding="utf-8"))
    spoken = "A note.\n\nRead this — now.\n\nCode example omitted."
    assert data["text"] == spoken and data["src"] == "My-note.m4a" and data["title"] == "A note"
    assert [w["text"] for w in data["words"]] == [w.text for w in tokenize(spoken)]
    assert box.requests() == [{"format": "m4a", "voice": "af_heart", "speed": 1.25, "text": spoken}]
    assert "8 words" in result.stdout and "Changed for listening: 1 code example left out" in result.stdout
    assert "<h1>A note</h1>" in (out / "My-note.html").read_text(encoding="utf-8")

    # Standard input, another folder, a name; the same name again is not overwritten.
    for expected in ("talk", "talk-2"):
        piped = box.run("say", "-", "--out", str(box.tmp / "o"), "--name", "talk", stdin="Hello **there**.")
        assert piped.returncode == 0, piped.stderr
        assert json.loads((box.tmp / "o" / f"{expected}.json").read_text())["text"] == "Hello there."

    # A plain .txt file is not treated as Markdown.
    (box.tmp / "plain.txt").write_text("Keep *these* stars.", encoding="utf-8")
    assert box.run("say", "plain.txt", "--out", "o").returncode == 0
    assert box.requests()[-1]["text"] == "Keep *these* stars."

    # The server's own message comes through when it refuses.
    refused = box.run("say", "plain.txt", "--voice", "nope", "--out", "o")
    assert refused.returncode == 1 and "Unknown voice 'nope'." in refused.stderr


@needs_bash
def test_say_cuts_a_long_text_into_parts(box):
    (box.tmp / "long.md").write_text("\n\n".join(f"Paragraph number {n} has a few words in it." for n in range(1, 9)), encoding="utf-8")
    result = box.run("say", "long.md", "--out", "o", "--page", FAKE_MAX="120")
    assert result.returncode == 0, result.stderr
    names = sorted(p.name for p in (box.tmp / "o").iterdir())
    assert names[:3] == ["long-1.html", "long-1.json", "long-1.m4a"] and len(names) == 12
    assert "in 4 parts" in result.stdout
    assert all(len(r["text"]) <= 120 for r in box.requests())
    assert "(part 2 of 4)" in json.loads((box.tmp / "o" / "long-2.json").read_text())["title"]


@needs_bash
def test_say_never_overwrites_a_later_part(box):
    (box.tmp / "long.md").write_text("\n\n".join(f"Paragraph number {n} has a few words in it." for n in range(1, 9)), encoding="utf-8")
    (box.tmp / "o").mkdir()
    keep = {"long-3.m4a": b"OLD AUDIO", "long-1.json": b"OLD JSON", "long-4.html": b"OLD PAGE"}
    for name, data in keep.items():
        (box.tmp / "o" / name).write_bytes(data)
    result = box.run("say", "long.md", "--out", "o", "--page", FAKE_MAX="120")
    assert result.returncode == 0, result.stderr
    for name, data in keep.items():
        assert (box.tmp / "o" / name).read_bytes() == data, f"{name} was overwritten"
    assert (box.tmp / "o" / "long-2-1.m4a").read_bytes() == b"FAKE-M4A", "the run moved to the next free name"
    assert not (box.tmp / "o" / "long-2.m4a").exists()


@needs_bash
def test_say_refuses_secrets_until_told(box):
    (box.tmp / "env.md").write_text("Notes\n\napi_key = abc123def456ghi789\n", encoding="utf-8")
    refused = box.run("say", "env.md", "--out", "o")
    assert refused.returncode == 3
    assert "looks like it contains secrets" in refused.stderr and "(line 3)" in refused.stderr and "abc123" not in refused.stderr
    assert box.requests() == [] and not (box.tmp / "o").exists(), "nothing is sent or written"
    assert box.run("say", "env.md", "--out", "o", "--read-secrets").returncode == 0


@needs_bash
def test_play_quiet_and_helper_only_options(box):
    result = box.run("say", "-", "--out", "o", "--name", "p", "--play", stdin="Hello.")
    assert result.returncode == 0, result.stderr
    assert "Playing" in result.stdout
    played = box.tmp / "played.txt"
    for _ in range(50):
        if played.exists():
            break
        time.sleep(0.1)
    assert played.read_text().split() == ["-v", "1", str((box.tmp / "o" / "p.m4a").resolve())]
    assert "Playback stopped." in box.run("quiet").stdout
    assert box.run("quiet").stdout == ""

    assert "READ_ALOUD_VOLUME must be" in box.run("play", "o/p.m4a", READ_ALOUD_VOLUME="11").stderr
    assert "File not found" in box.run("play", "o/none.m4a").stderr
    for option in ("--server", "--component=x"):
        refused = box.run("say", "-", option, "http://example.com", stdin="Hello.")
        assert refused.returncode == 1 and "set by the helper" in refused.stderr
    assert box.run("say").returncode == 1 and box.run("frobnicate").returncode == 1


@needs_bash
def test_clean_voices_and_page_commands(box):
    cleaned = box.run("clean", "-", stdin="# Title\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert cleaned.stdout == "Title.\n\nTable omitted.\n" and "1 table left out" in cleaned.stderr
    assert box.requests() == [] and not (box.cache / "run" / "server.pid").exists(), "clean needs no server"
    voices = box.run("voices")
    assert "af_heart" in voices.stdout and "(default)" in voices.stdout
    assert box.run("say", "-", "--out", "o", "--name", "later", stdin="Hello again.").returncode == 0
    page = box.run("page", "o/later.json", "--title", "Later")
    assert page.returncode == 0 and page.stdout.strip() == str((box.tmp / "o" / "later.html").resolve())
    assert "<h1>Later</h1>" in (box.tmp / "o" / "later.html").read_text(encoding="utf-8")
    again = box.run("page", "o/later.json", "--title", "Other")
    assert again.returncode == 1 and "not overwritten" in again.stderr
    assert "<h1>Later</h1>" in (box.tmp / "o" / "later.html").read_text(encoding="utf-8")


@needs_bash
def test_missing_tools_name_the_fix(box):
    bare = box.tmp / "bare"
    bare.mkdir()
    for tool in ("bash", "cat", "dirname", "grep", "ps", "curl", "sh", "rm", "mkdir", "chmod"):
        if shutil.which(tool):
            (bare / tool).symlink_to(shutil.which(tool))
    no_uv = box.run("start", PATH=str(bare))
    assert no_uv.returncode == 1 and "'uv' is needed" in no_uv.stderr and "brew install uv" in no_uv.stderr
    (bare / "uv").symlink_to(box.tmp / "bin" / "uv")
    no_ffmpeg = box.run("start", PATH=str(bare))
    assert no_ffmpeg.returncode == 1 and "ffmpeg is needed" in no_ffmpeg.stderr and "brew install ffmpeg" in no_ffmpeg.stderr
