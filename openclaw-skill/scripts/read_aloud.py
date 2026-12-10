#!/usr/bin/env python3
"""The parts of the read-aloud skill that are easier in Python than in shell. Standard library only.

  read_aloud.py clean <file|->                 print the text as it will be spoken
  read_aloud.py say <file|-> --server URL ...  make <name>.m4a and <name>.json (and <name>.html with --page)
  read_aloud.py page <name.json> --component read-along.js
  read_aloud.py voices --server URL

It talks only to the voice server on this computer (the address must be 127.0.0.1, ::1 or localhost), never
follows a redirect, and never overwrites a file that is already there.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

CODE_NOTE = "Code example omitted."
TABLE_NOTE = "Table omitted."
MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".mdx"}
DEFAULT_OUT = "~/Downloads/read-aloud"
# The first letter of a voice id is its language.
_LANGUAGES = {"a": "en-US", "b": "en-GB", "e": "es", "f": "fr", "h": "hi", "i": "it", "p": "pt-BR"}


# ---- text cleaning -------------------------------------------------------------------------

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s+(.*?))?\s*#*\s*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-{2,})\s*$")
_RULE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
_DEFINITION = re.compile(r"^ {0,3}\[[^\]]+\]:\s*\S.*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+(?:\[[ xX]\]\s+)?(.*)$")
_QUOTE = re.compile(r"^\s{0,3}(?:>\s?)+")
_URL = re.compile(r"""(?:https?://|www\.)[^\s<>"'`\[\]]+""")
_SENTENCE_END = re.compile(r"""[.!?…:;]["'”’)\]]*$""")


def _site(url: str) -> str:
    """'https://www.example.com/a/b?c=1' -> 'example.com'. A listener does not want the rest."""
    url = url if "://" in url else "http://" + url
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    return host[4:] if host.startswith("www.") else host


def _replace_urls(text: str, notes: dict) -> str:
    def swap(match: re.Match) -> str:
        url = match.group(0)
        tail = ""
        # Punctuation that ends the sentence is not part of the address.
        while url and (url[-1] in ".,;:!?…”’'\"*_~" or (url[-1] == ")" and url.count("(") < url.count(")"))):
            tail = url[-1] + tail
            url = url[:-1]
        site = _site(url)
        if not site:
            return match.group(0)
        notes["links"] += 1
        return site + tail

    return _URL.sub(swap, text)


def _sentence(text: str) -> str:
    """Headings and list items have no full stop; without one the voice runs straight on."""
    text = text.strip()
    return text if not text or _SENTENCE_END.search(text) else text + "."


def _inline(text: str, notes: dict) -> str:
    """Markdown inside a line: keep the words, drop the markup."""
    kept: list[str] = []

    def keep(value: str) -> str:
        kept.append(value)
        return f"\x00{len(kept) - 1}\x00"

    # Code spans first, so that * and _ inside them are left alone.
    text = re.sub(r"(`+)(.+?)\1", lambda m: keep(_replace_urls(m.group(2).strip(), notes)), text)
    text = re.sub(r"\\([\\`*_{}\[\]()#+\-.!|>~])", lambda m: keep(m.group(1)), text)
    text = re.sub(r"!\[[^\]]*\]\((?:[^()\s]|\([^()]*\))*(?:\s+\"[^\"]*\")?\)", "", text)  # images
    text = re.sub(r"!\[[^\]]*\]\[[^\]]*\]", "", text)
    text = re.sub(r"\[\^[^\]]+\]", "", text)  # footnote marks
    text = re.sub(r"\[([^\]]+)\]\((?:[^()\s]|\([^()]*\))*(?:\s+\"[^\"]*\")?\)", r"\1", text)  # [text](address)
    text = re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", text)  # [text][reference]
    text = re.sub(r"<((?:https?://|www\.)[^>\s]+)>", r"\1", text)  # <https://...>
    text = _replace_urls(text, notes)
    text = re.sub(r"<!--.*?-->", "", text)
    text = re.sub(r"<([^\s<>@]+@[^\s<>@]+)>", r"\1", text)  # <name@example.com>
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"</?[A-Za-z][^<>]*>", "", text)  # other HTML tags
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])", r"\1", text)
    text = re.sub(r"(?<![A-Za-z0-9_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![A-Za-z0-9_])", r"\1", text)
    text = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"\1", text)
    text = html.unescape(text)
    text = re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)
    return re.sub(r"\s+", " ", text).strip()


def clean_markdown(source: str) -> tuple[str, dict]:
    """Markdown to text for listening. Returns (text, notes); paragraphs are separated by a blank line.

    Headings become sentences, links keep their words, code blocks become one spoken
    "Code example omitted.", tables become "Table omitted.", web addresses shrink to the site name.
    """
    notes = {"code_blocks": 0, "tables": 0, "links": 0}
    source = source.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    front = re.match(r"---[ \t]*\n.*?\n(?:---|\.\.\.)[ \t]*(?:\n|$)", source, re.S)
    if front:
        source = source[front.end() :]
    source = re.sub(r"<!--.*?-->", "", source, flags=re.S)
    source = re.sub(r"<(script|style)\b.*?</\1\s*>", "", source, flags=re.S | re.I)

    paragraphs: list[str] = []
    current: list[str] = []  # the pieces of the paragraph being read
    in_list = False

    def close() -> None:
        nonlocal in_list
        if in_list and current:
            current[-1] = _sentence(current[-1])
        in_list = False
        if current:
            text = " ".join(piece for piece in current if piece)
            if text:
                paragraphs.append(text)
            current.clear()

    def note(text: str) -> None:
        close()
        if not paragraphs or paragraphs[-1] != text:  # two code blocks in a row are announced once
            paragraphs.append(text)

    lines = source.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        fence = _FENCE.match(line)
        if fence:
            marker = fence.group(1)
            i += 1
            while i < len(lines) and not re.match(r"^ {0,3}" + re.escape(marker[0]) + "{" + str(len(marker)) + r",}\s*$", lines[i]):
                i += 1
            i += 1
            notes["code_blocks"] += 1
            note(CODE_NOTE)
            continue
        if re.match(r"^\s*<pre\b", line, re.I):
            while i < len(lines) and not re.search(r"</pre\s*>", lines[i], re.I):
                i += 1
            i += 1
            notes["code_blocks"] += 1
            note(CODE_NOTE)
            continue
        if "|" in line and i + 1 < len(lines) and "|" in lines[i + 1] and _TABLE_SEPARATOR.match(lines[i + 1]):
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                i += 1
            notes["tables"] += 1
            note(TABLE_NOTE)
            continue
        if not line.strip():
            close()
            i += 1
            continue
        if _RULE.match(line) and not (current and not in_list and _SETEXT.match(line)):
            close()
            i += 1
            continue
        if _DEFINITION.match(line):
            i += 1
            continue
        line = _QUOTE.sub("", line)
        heading = _HEADING.match(line)
        if heading:
            close()
            title = _sentence(_inline(heading.group(1) or "", notes))
            if title:
                paragraphs.append(title)
            i += 1
            continue
        if _SETEXT.match(line) and current and not in_list:  # "Title" over a row of === or ---
            title = _sentence(" ".join(current))
            current.clear()
            paragraphs.append(title)
            i += 1
            continue
        item = _LIST_ITEM.match(line)
        if item:
            if current:
                current[-1] = _sentence(current[-1])
            current.append(_inline(item.group(1), notes))
            in_list = True
            i += 1
            continue
        piece = _inline(line, notes)
        if in_list and current:
            current[-1] = (current[-1] + " " + piece).strip()  # a wrapped list item
        else:
            current.append(piece)
        i += 1
    close()
    return "\n\n".join(paragraphs), notes


def clean_plain(source: str) -> tuple[str, dict]:
    """Plain text: keep the words as they are, join wrapped lines, shrink web addresses."""
    notes = {"code_blocks": 0, "tables": 0, "links": 0}
    source = source.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    paragraphs = []
    for block in re.split(r"\n[ \t]*\n+", source):
        text = re.sub(r"\s+", " ", _replace_urls(block, notes)).strip()
        if text:
            paragraphs.append(text)
    return "\n\n".join(paragraphs), notes


def clean(source: str, kind: str) -> tuple[str, dict]:
    return clean_markdown(source) if kind == "markdown" else clean_plain(source)


def describe(notes: dict) -> str:
    parts = []
    if notes["code_blocks"]:
        parts.append(f"{notes['code_blocks']} code example{'s' if notes['code_blocks'] != 1 else ''} left out")
    if notes["tables"]:
        parts.append(f"{notes['tables']} table{'s' if notes['tables'] != 1 else ''} left out")
    if notes["links"]:
        parts.append(f"{notes['links']} web address{'es' if notes['links'] != 1 else ''} shortened to the site name")
    return ", ".join(parts)


# ---- secrets -------------------------------------------------------------------------------

_SECRETS = [
    ("a private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("an API key", re.compile(r"\b(?:sk|pk|rk)[-_](?:(?:live|test|proj|ant|or)[-_])?[A-Za-z0-9_-]{20,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("a signed token (JWT)", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]*")),
    ("a bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*")),
    (
        "a password or key written out",
        re.compile(
            r"""(?ix)\b(?:pass(?:word|wd|phrase)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|client[_-]?secret)
            \b["']?\s*[:=]\s*["']?(?=[^\s"']*\d)(?=[^\s"']*[A-Za-z])[^\s"']{8,}"""
        ),
    ),
]


def find_secrets(text: str) -> list[str]:
    """What looks like a secret, as "kind (line N)". Never returns the secret itself."""
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        for kind, pattern in _SECRETS:
            if pattern.search(line):
                found.append(f"{kind} (line {number})")
                break
    return found


# ---- talking to the local server -----------------------------------------------------------


class Problem(Exception):
    """Something to tell the user, already worded as what to do."""


_LOOPBACK = ("127.0.0.1", "::1", "localhost")


def local_server(address: str) -> str:
    """The voice server's address, if it is on this computer (http, loopback host, no path). Otherwise Problem."""
    address = address.rstrip("/")
    try:
        parts = urlsplit(address)
        parts.port  # a bad port raises ValueError
    except ValueError:
        parts = None
    if (
        parts is None
        or parts.scheme != "http"
        or parts.hostname not in _LOOPBACK
        or parts.path
        or parts.query
        or parts.fragment
        or parts.username is not None
        or parts.password is not None
    ):
        raise Problem(f"The voice server must be on this computer (http://127.0.0.1:PORT), not {address}.")
    return address


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the local server has no reason to send one, and following it could take the
    request (and the Authorization header) to another computer."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib hook
        raise Problem(f"The voice server answered with a redirect ({code}) to {newurl}. Redirects are refused: nothing was sent there.")


# Never through a proxy and never following a redirect: the text and the token must not leave this computer.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def _call(server: str, path: str, body: dict | None = None, timeout: float = 30):
    server = local_server(server)  # checked again here, right before anything (the token included) is sent
    url = server + path
    if urlsplit(url).hostname not in _LOOPBACK or not path.startswith("/"):
        raise Problem(f"Refusing to send a request to {url}: only the voice server on this computer is allowed.")
    headers = {}
    token = os.environ.get("READ_ALONG_VOICE_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            if response.geturl() != url:  # belt and braces: the answer must come from the address asked
                raise Problem(f"The voice server answer came from {response.geturl()}, not {url}. Nothing was saved.")
            return response.read()
    except urllib.error.HTTPError as error:
        if 300 <= error.code < 400:
            raise Problem(f"The voice server answered with a redirect ({error.code}). Redirects are refused.") from None
        try:
            message = json.loads(error.read().decode("utf-8"))["message"]
        except Exception:
            message = f"The voice server answered {error.code}."
        raise Problem(message) from None
    except (urllib.error.URLError, OSError) as error:
        raise Problem(f"The voice server at {server} did not answer ({getattr(error, 'reason', error)}). Start it with: read-aloud.sh start") from None


def split_text(text: str, limit: int) -> list[str]:
    """Cut at paragraphs (then sentences, then spaces) so each part fits in one request."""
    parts: list[str] = []
    current = ""
    for paragraph in text.split("\n\n"):
        pieces = [paragraph]
        if len(paragraph) > limit:
            pieces, line = [], ""
            for sentence in re.split(r"(?<=[.!?…])\s+", paragraph):
                while len(sentence) > limit:
                    cut = sentence.rfind(" ", 0, limit)
                    cut = cut if cut > 0 else limit
                    if line:
                        pieces.append(line)
                        line = ""
                    pieces.append(sentence[:cut])
                    sentence = sentence[cut:].strip()
                if line and len(line) + 1 + len(sentence) > limit:
                    pieces.append(line)
                    line = sentence
                else:
                    line = (line + " " + sentence).strip()
            if line:
                pieces.append(line)
        for piece in pieces:
            if current and len(current) + 2 + len(piece) > limit:
                parts.append(current)
                current = piece
            else:
                current = current + "\n\n" + piece if current else piece
    if current:
        parts.append(current)
    return parts


def safe_name(name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")
    return name[:80] or "speech"


def planned_files(base: Path, parts: int, page: bool) -> list[Path]:
    """Every file a run with this base name will write."""
    pieces = [base] if parts == 1 else [base.with_name(f"{base.name}-{n}") for n in range(1, parts + 1)]
    suffixes = (".m4a", ".json", ".html") if page else (".m4a", ".json")
    return [piece.with_name(piece.name + suffix) for piece in pieces for suffix in suffixes]


def free_base(folder: Path, name: str, parts: int = 1) -> Path:
    """<folder>/<name>, or <name>-2, <name>-3 ... such that none of the files the run will write exists yet.

    The .html of every part is always checked (even without --page), and so are the unnumbered names, so a
    later `page` command or a single-part run never lands on a file from another run either.
    """
    n = 1
    while True:
        base = folder / (name if n == 1 else f"{name}-{n}")
        planned = planned_files(base, parts, True) + planned_files(base, 1, True)
        if not any(path.exists() or path.is_symlink() for path in planned):
            return base
        n += 1
        if n > 10000:
            raise Problem(f"Could not find a free file name for {name} in {folder}.")


_NEW_FILE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


def write_new(path: Path, data: bytes) -> None:
    """Create path and write data. Every file this helper writes goes through here.

    O_CREAT|O_EXCL|O_NOFOLLOW: the call fails if anything (a file, or a symlink even to nowhere) is already at
    path, so an existing file is never truncated and a symlink is never followed.
    """
    try:
        fd = os.open(path, _NEW_FILE, 0o644)
    except FileExistsError:
        raise Problem(f"{path} already exists and was not overwritten. Nothing else was written for it; try again.") from None
    except OSError as error:
        raise Problem(f"Could not create {path} ({error.strerror}). Nothing was overwritten.") from None
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)


def output_folder(value: str, create: bool = True) -> Path:
    """The output folder, made if needed. Symlinks are never followed: the folder and every folder above it
    must be real folders, so generated files cannot be redirected somewhere else. The path is not resolved."""
    folder = Path(value).expanduser().absolute()
    def check() -> None:
        for part in [folder, *folder.parents]:
            if part.is_symlink():
                raise Problem(f"{part} is a symlink. The output folder and the folders above it must be real folders; "
                              f"use the real path instead (for example {Path(os.path.realpath(folder))}). Nothing was written.")
    check()
    if create:
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise Problem(f"Could not make the output folder {folder} ({error.strerror}). Nothing was written.") from None
        check()
    if not folder.is_dir():
        raise Problem(f"{folder} is not a folder. Nothing was written.")
    return folder


def refuse_existing(path: Path) -> None:
    """Fail early, before any work, if path (or a symlink at path) is already there."""
    if path.exists() or path.is_symlink():
        raise Problem(f"{path} already exists and was not overwritten. Nothing was written.")


def minutes(seconds: float) -> str:
    seconds = int(round(seconds))
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


# ---- the page ------------------------------------------------------------------------------

_PAGE_STYLE = """
:root { color-scheme: light dark; --bg: #f7f5f0; --ink: #1d1c1a; --soft: #5f5b54; --line: #ddd8cd; }
@media (prefers-color-scheme: dark) { :root { --bg: #111417; --ink: #e9e6df; --soft: #a39f96; --line: #2a2f35; } }
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--bg); color: var(--ink);
  font: 1.1875rem/1.7 Charter, "Iowan Old Style", Georgia, serif; }
main { max-width: 42rem; margin: 0 auto;
  padding: calc(2rem + env(safe-area-inset-top)) calc(1.25rem + env(safe-area-inset-right))
    calc(9rem + env(safe-area-inset-bottom)) calc(1.25rem + env(safe-area-inset-left)); }
h1 { font: 700 1.75rem/1.25 system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 0 .5rem; text-wrap: balance; }
.meta { font: .9375rem/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; color: var(--soft);
  margin: 0 0 1.75rem; padding-bottom: 1.25rem; border-bottom: 1px solid var(--line); }
read-along { display: block; }
read-along p { margin: 0 0 1.15em; }
"""

_PAGE_SCRIPT = """
const data = JSON.parse(document.getElementById('read-aloud-data').textContent);
const reader = document.getElementById('reader');
await customElements.whenDefined('read-along');
reader.text = data.text;
reader.audio = { src: data.src, words: data.words };
"""


def _csp_hash(script: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii") + "'"


def build_page(data: dict, component: str, title: str) -> str:
    """One HTML file that plays data['src'] (which sits next to it) and highlights each word.

    The <read-along> component and the word timings are inside the file, so it works when opened
    straight from disk, and its Content-Security-Policy allows no request except the audio file.
    """
    if "</script" in component.lower():
        raise Problem("The read-along.js file contains '</script' and cannot be put inside a page.")
    component = component.strip() + "\n"
    payload = json.dumps({"text": data["text"], "src": data["src"], "words": [{"start": w["start"], "end": w.get("end")} for w in data["words"]]}, ensure_ascii=False)
    payload = payload.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    policy = (
        "default-src 'none'; "
        f"script-src {_csp_hash(component)} {_csp_hash(_PAGE_SCRIPT)}; "
        "style-src 'unsafe-inline'; media-src 'self' file:; img-src data:; base-uri 'none'; form-action 'none'"
    )
    words = len(data["words"])
    meta = f"{minutes(data.get('duration') or 0)} · {words} word{'s' if words != 1 else ''} · voice {data.get('voice', '')}"
    if data.get("timings") == "estimated":
        meta += " · word timings are estimated for this language"
    return (
        "<!doctype html>\n"
        f'<html lang="{html.escape(data.get("lang") or "en", quote=True)}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">\n'
        '<meta name="referrer" content="no-referrer">\n'
        f"<title>{html.escape(title)}</title>\n<style>{_PAGE_STYLE}</style>\n</head>\n<body>\n<main>\n"
        f"<h1>{html.escape(title)}</h1>\n<p class=\"meta\">{html.escape(meta)}</p>\n"
        f'<read-along id="reader" theme="auto" storage-key="read-aloud:{html.escape(data["src"], quote=True)}"></read-along>\n'
        "</main>\n"
        f'<script type="application/json" id="read-aloud-data">{payload}</script>\n'
        "<!-- The <read-along> web component, MIT licence, https://github.com/macman321/read-along -->\n"
        f'<script type="module">{component}</script>\n'
        f'<script type="module">{_PAGE_SCRIPT}</script>\n'
        "</body>\n</html>\n"
    )


def write_page(json_file: Path, component_file: Path, title: str | None = None) -> Path:
    data = json.loads(json_file.read_text(encoding="utf-8"))
    if not (json_file.parent / data["src"]).exists():
        raise Problem(f"The audio file {data['src']} is not next to {json_file}. Keep the two together.")
    try:
        component = component_file.read_text(encoding="utf-8")
    except OSError:
        raise Problem(f"Could not read the <read-along> component at {component_file}.") from None
    page = json_file.with_suffix(".html")
    if page.exists() or page.is_symlink():
        raise Problem(f"{page} already exists and was not overwritten. Move or delete it first if a new page is wanted.")  # write_new refuses it too
    write_new(page, build_page(data, component, title or data.get("title") or json_file.stem).encode("utf-8"))
    return page


# ---- commands ------------------------------------------------------------------------------


def read_input(source: str, kind: str) -> tuple[str, str, str]:
    """Returns (text, kind, name)."""
    if source == "-":
        return sys.stdin.read(), ("markdown" if kind == "auto" else kind), time.strftime("speech-%Y%m%d-%H%M%S")
    path = Path(source).expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Problem(f"File not found: {path}. Check the path.") from None
    except IsADirectoryError:
        raise Problem(f"{path} is a folder. Give a text or Markdown file.") from None
    except UnicodeDecodeError:
        raise Problem(f"{path} is not UTF-8 text. Save it as plain text or Markdown and try again.") from None
    if kind == "auto":
        kind = "markdown" if path.suffix.lower() in MARKDOWN_SUFFIXES else "text"
    return text, kind, path.stem


def first_heading(source: str) -> str | None:
    match = re.search(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.sub(r"^ {0,3}(`{3,}|~{3,}).*?^ {0,3}\1.*?$", "", source, flags=re.S | re.M), re.M)
    return _inline(match.group(1), {"links": 0}) if match else None


def cmd_clean(args) -> int:
    source, kind, _ = read_input(args.input, args.kind)
    text, notes = clean(source, kind)
    print(text)
    if describe(notes):
        print(f"({describe(notes)})", file=sys.stderr)
    return 0


def cmd_say(args) -> int:
    server = local_server(args.server)
    source, kind, name = read_input(args.input, args.kind)
    secrets = find_secrets(source)
    if secrets and not args.read_secrets:
        shown = "; ".join(secrets[:8]) + (f"; and {len(secrets) - 8} more" if len(secrets) > 8 else "")
        print(
            f"Not read: this text looks like it contains secrets: {shown}.\n"
            "Tell the user what was found and ask. Only if they say to read it anyway, run again with --read-secrets.",
            file=sys.stderr,
        )
        return 3
    text, notes = clean(source, kind)
    if not re.search(r"[^\W_]", text):
        raise Problem("There are no words to read in this text.")
    health = json.loads(_call(server, "/health"))
    limit = int(health.get("max_text_chars") or 20000)
    parts = split_text(text, limit)

    folder = output_folder(args.out or DEFAULT_OUT)
    base = free_base(folder, safe_name(args.name or name), len(parts))
    title = args.title or (first_heading(source) if kind == "markdown" else None) or (args.name or name)

    body = {"format": "m4a"}
    if args.voice:
        body["voice"] = args.voice
    if args.speed is not None:
        body["speed"] = args.speed
    written, audio_files, total_words, total_seconds, estimated = [], [], 0, 0.0, ""
    for number, part in enumerate(parts, 1):
        answer = json.loads(_call(server, "/speak", {**body, "text": part}, timeout=1800))
        if len(answer["words"]) != answer["word_count"]:
            raise Problem("The voice server returned a different number of timings than words. Nothing was saved.")
        piece = base if len(parts) == 1 else base.with_name(f"{base.name}-{number}")
        audio_file = piece.with_name(piece.name + ".m4a")
        if not re.fullmatch(r"/audio/[A-Za-z0-9]+\.m4a", answer["audio_path"]):
            raise Problem("The voice server returned an audio link this helper does not recognise. Nothing was saved.")
        write_new(audio_file, _call(server, answer["audio_path"], timeout=120))
        json_file = piece.with_name(piece.name + ".json")
        part_title = title if len(parts) == 1 else f"{title} (part {number} of {len(parts)})"
        data = {
            "title": part_title,
            "lang": _LANGUAGES.get(answer["voice"][:1], "en"),
            "text": part,
            "src": audio_file.name,
            "duration": answer["duration"],
            "voice": answer["voice"],
            "speed": answer["speed"],
            "format": "m4a",
            "timings": answer["timings"],
            "words": answer["words"],
        }
        write_new(json_file, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
        written += [audio_file, json_file]
        audio_files.append(audio_file)
        if args.page:
            written.append(write_page(json_file, Path(args.component), part_title))
        total_words += answer["word_count"]
        total_seconds += answer["duration"]
        if answer["timings"] == "estimated":
            estimated = answer.get("timings_note") or "Word timings are estimated for this language."
        voice, speed = answer["voice"], answer["speed"]

    print(f"{total_words} words, {minutes(total_seconds)} of audio, voice {voice}, speed {speed}" + (f", in {len(parts)} parts" if len(parts) > 1 else ""))
    for path in written:
        print(f"  {path}  ({path.stat().st_size / 1024:.0f} KB)")
    if describe(notes):
        print(f"Changed for listening: {describe(notes)}.")
    if estimated:
        print(f"Note: {estimated}")
    for path in audio_files:  # one machine-readable line per audio file, read by the shell wrapper for --play
        print(f"AUDIO: {path}")
    return 0


def cmd_page(args) -> int:
    json_file = Path(args.json).expanduser().absolute()
    if json_file.is_symlink():
        raise Problem(f"{json_file} is a symlink. Give the real timings file; the page is written next to it. Nothing was written.")
    folder = output_folder(str(json_file.parent), create=False)
    print(write_page(folder / json_file.name, Path(args.component), args.title))
    return 0


def cmd_voices(args) -> int:
    listing = json.loads(_call(local_server(args.server), "/voices"))
    for voice in listing["voices"]:
        mark = "  (default)" if voice["id"] == listing.get("default") else ""
        print(f"{voice['id']:<14}{voice['language']:<22}{voice['gender']:<8}word times: {voice['timings']}{mark}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="read_aloud.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def kinds(command) -> None:
        group = command.add_mutually_exclusive_group()
        group.add_argument("--markdown", dest="kind", action="store_const", const="markdown", help="treat the input as Markdown")
        group.add_argument("--plain", dest="kind", action="store_const", const="text", help="treat the input as plain text")
        command.set_defaults(kind="auto")

    c = sub.add_parser("clean", help="print the text as it will be spoken")
    c.add_argument("input")
    kinds(c)
    c.set_defaults(run=cmd_clean)

    s = sub.add_parser("say", help="make the audio and timings")
    s.add_argument("input")
    s.add_argument("--server", required=True)
    s.add_argument("--voice")
    s.add_argument("--speed", type=float)
    s.add_argument("--out", help=f"folder to write into (default {DEFAULT_OUT})")
    s.add_argument("--name", help="file name without extension (default: the input file's name)")
    s.add_argument("--title", help="title shown on the page")
    s.add_argument("--page", action="store_true", help="also write <name>.html")
    s.add_argument("--component", help="path to read-along.js (needed with --page)")
    s.add_argument("--read-secrets", action="store_true", help="read the text even though it looks like it contains secrets")
    kinds(s)
    s.set_defaults(run=cmd_say)

    p = sub.add_parser("page", help="write <name>.html for an existing <name>.json")
    p.add_argument("json")
    p.add_argument("--component", required=True)
    p.add_argument("--title")
    p.set_defaults(run=cmd_page)

    v = sub.add_parser("voices", help="list the voices")
    v.add_argument("--server", required=True)
    v.set_defaults(run=cmd_voices)

    args = parser.parse_args(argv)
    if args.command == "say" and args.page and not args.component:
        parser.error("--page needs --component")
    try:
        return args.run(args)
    except Problem as problem:
        print(str(problem), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
