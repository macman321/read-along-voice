# read-along-voice

A small server for your own computer that turns text into natural-sounding speech **and tells you exactly when
each word is spoken**. It is the voice for [`<read-along>`](https://github.com/macman321/read-along), a web
component that highlights each word as it is read aloud.

- Runs entirely on your machine with the open [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) model.
  Your text is never sent anywhere.
- One answer gives you an audio file plus a start and end time for every word, lined up one for one with the
  words `<read-along>` finds. Numbers, quotes, hyphens, abbreviations and em dashes included.
- One command to start. No account, no API key, no cloud.

![The demo page reading Alice in Wonderland aloud: one word is highlighted and a control bar sits below the text](docs/demo-desktop-light.png)

<p>
  <img src="docs/demo-phone-dark.png" alt="Phone size, dark theme, while reading" width="260">
  <img src="docs/demo-phone-voices.png" alt="Phone size, light theme, with the voice list open" width="260">
</p>

Want to hear it first? [`samples/alice.m4a`](samples/alice.m4a) is 95 seconds of real output, and
[`samples/alice.json`](samples/alice.json) holds its word timings.

## Start in 2 minutes

You need a Mac, Linux or Windows (WSL) computer with:

- [uv](https://docs.astral.sh/uv/) (macOS: `brew install uv`), which fetches Python and the packages for you;
- [ffmpeg](https://ffmpeg.org/) (macOS: `brew install ffmpeg`) for small M4A/MP3 files. Without it you get WAV only.

```sh
git clone https://github.com/macman321/read-along-voice
cd read-along-voice
./run.sh
```

The first run installs the packages into a `.venv` folder inside the project (about 1 GB, mostly PyTorch) and
downloads the model (about 330 MB) from Hugging Face. After that it starts in a few seconds and works offline.

When you see `Listening on http://127.0.0.1:8123`, open **<http://127.0.0.1:8123/demo/>**, paste some text and
press **Speak**.

If port 8123 is taken, the server tells you a free one: `./run.sh --port 8124`.

Prefer not to clone? `uvx --from "git+https://github.com/macman321/read-along-voice[kokoro]" read-along-voice serve`
should also work, but it installs the newest matching packages instead of the pinned ones in `uv.lock`.

## Use it with `<read-along>`

Put [`read-along.js`](https://github.com/macman321/read-along) next to your page, start this server, and paste:

```html
<script type="module" src="read-along.js"></script>

<read-along id="story">
  <p>Alice was beginning to get very tired of sitting by her sister on the bank.</p>
  <p>“And what is the use of a book,” thought Alice, “without pictures or conversations?”</p>
</read-along>

<script type="module">
  const el = document.getElementById('story');
  const answer = await fetch('http://127.0.0.1:8123/speak', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: el.text, voice: 'af_heart' }),
  }).then(r => r.json());

  el.audio = { src: answer.audio_url, words: answer.words };
</script>
```

That is all. `el.text` is the element's words; the server returns one `{ start, end }` per word in the same
order; `el.audio` switches the element from the browser's voice to this one. Tapping a word, speed, sentence
skipping and the saved position keep working.

Two things to know:

- Your page must be on the server's allow-list. Pages served from your own computer (`http://localhost:...`) are
  allowed by default. For a real site, add its address to `allowed_origins` in `config.toml`. A page opened
  straight from a file (`file://`) is not allowed; serve it with any local web server.
- For paragraph pauses, send text with a blank line between paragraphs (as the demo page does).
  `el.text` joins everything with spaces, which works but reads without paragraph pauses.

### Make files ahead of time instead

If your text does not change, you do not need a running server at all. Make the audio once and ship it:

```sh
uv run --extra kokoro read-along-voice speak chapter1.txt -o public/audio/
# writes public/audio/chapter1.m4a and public/audio/chapter1.json
```

```js
const data = await fetch('audio/chapter1.json').then(r => r.json());
el.text = data.text;
el.audio = { src: 'audio/' + data.src, words: data.words };
```

Options: `--voice bm_george`, `--speed 1.1`, `--format mp3`, `--bitrate 40`. `-o out/` writes into a folder;
`-o out` writes `out.m4a` and `out.json`.

## Use it from your agent (OpenClaw)

This repository is also an agent skill, so an [OpenClaw](https://openclaw.ai) agent (or any agent that reads
`SKILL.md` files, such as Claude Code) can read things to you with this server.

```sh
openclaw skills install @macman321/read-aloud            # from ClawHub
openclaw skills install git:macman321/read-along-voice   # or straight from this repository
```

Then ask, for example:

> Read notes/chapter1.md to me, and make the page that highlights the words.

The agent starts the server on `127.0.0.1` (on the first free port from 8123), tidies the text for listening
(headings become sentences, links keep their words, code blocks become a spoken "Code example omitted.", tables
"Table omitted."), and writes `chapter1.m4a`, `chapter1.json` (the word timings) and, if you asked, a
`chapter1.html` that plays the audio with word highlighting, into `~/Downloads/read-aloud/` or a folder you
name. On a Mac it can play the result straight away. The page is one file with `<read-along>` and the timings
inside it; it works opened from disk and makes no network requests.

The skill keeps everything on your machine: it never sends text to an online service, and it stops and asks
when a text looks like it contains passwords or keys. Its needs are the same as the server's: `uv`, `ffmpeg`,
about 1.5 GB of memory, and one download of the model.

The skill is [`openclaw-skill/`](openclaw-skill): `SKILL.md`, a shell helper and a small Python file with no
dependencies. The `SKILL.md`, `scripts/read-aloud.sh` and `scripts/read_aloud.py` at the top of the repository
are copies, kept in step by `python scripts/sync_skill.py`.

## API

Everything is JSON. Errors always look like `{ "error": "short_code", "message": "What to do about it." }`.

### `POST /speak`

```json
{ "text": "Hello there. It cost $5.", "voice": "af_heart", "speed": 1.0, "format": "m4a" }
```

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `text` | string, required | | What to say. Up to `max_text_chars` (20,000). A blank line starts a new paragraph. |
| `voice` | string | `af_heart` | A voice id from `GET /voices`. |
| `speed` | number | `1.0` | 0.5 to 2.0. |
| `format` | string | `m4a` | `m4a`, `mp3` or `wav`. |
| `audio` | string | `url` | `url` returns a link to the audio. `base64` also puts the file in the answer as `audio_base64`. |

The request must have the header `Content-Type: application/json`. The answer has this shape (times shortened
here for illustration):

```json
{
  "audio_url": "http://127.0.0.1:8123/audio/3b4b66fd…dbdf9.m4a",
  "audio_path": "/audio/3b4b66fd…dbdf9.m4a",
  "mime": "audio/mp4",
  "duration": 2.9,
  "words": [
    { "text": "Hello",  "start": 0.08, "end": 0.40 },
    { "text": "there.", "start": 0.40, "end": 0.80 },
    { "text": "It",     "start": 0.90, "end": 1.03 },
    { "text": "cost",   "start": 1.03, "end": 1.35 },
    { "text": "$5.",    "start": 1.35, "end": 2.08 }
  ],
  "word_count": 5,
  "voice": "af_heart",
  "speed": 1.0,
  "format": "m4a",
  "timings": "model",
  "cached": false
}
```

What the server promises about `words`, for any text:

- exactly one entry per word that `<read-along>` finds, in order (a "word" is a run of characters between spaces
  that has at least one letter or digit; an em dash also ends a word);
- times are in seconds, never negative, never after `duration`;
- start times never go backwards, and each `end` is at or after its `start` and not after the next `start`.

`timings` is `"model"` when the times come from the speech model, or `"estimated"` when they had to be guessed
(see [Voices](#voices)); then `timings_note` explains why.

| Status | `error` | When |
| --- | --- | --- |
| 400 | `text_missing`, `no_words`, `bad_text`, `unknown_voice`, `bad_speed`, `bad_format`, `bad_audio`, `bad_json` | Something in the request is wrong; the message says what. |
| 401 | `token_required` | The server has an API token and the request did not send it. |
| 403 | `origin_not_allowed` | The web page's address is not in `allowed_origins`. |
| 413 | `text_too_long`, `request_too_large` | Over `max_text_chars` or `max_request_bytes`. |
| 415 | `json_required` | Missing `Content-Type: application/json`. |
| 421 | `bad_host` | The server was reached under a name other than localhost / 127.0.0.1. |
| 500 | `speech_failed` | The model failed on this text. |
| 503 | `busy`, `cannot_speak` | Too many requests waiting, or the model / ffmpeg is not available (the message says how to fix it). |

### `GET /voices`

```json
{ "default": "af_heart",
  "voices": [ { "id": "af_heart", "name": "Heart", "lang": "en-US", "language": "American English",
                "gender": "female", "timings": "model", "installed": true } ] }
```

`installed: false` means the voice file (about 0.5 MB) is downloaded the first time it is used.

### `GET /health`

Returns `status`, `version`, `model_loaded`, `auth_required` and `max_text_chars`. Never needs a token, so a page
can tell "not running" from "needs a token".

### `GET /audio/<hash>.<format>`

The audio file from an earlier `/speak` answer. Supports range requests, so seeking works. Files stay until the
cache pushes them out; if a link has gone, call `/speak` again.

### Long text

Text is cut at paragraphs and sentences into pieces of up to about 300 characters (a very long sentence is cut
at a comma). Each piece is spoken, the pieces are joined into one file, and the word times run continuously
across the joins. A blank line adds a slightly longer pause. Everything is made before the answer is sent:
there is no streaming yet. At the speed we measured, each minute of speech takes about four seconds to make. For
books, send a chapter at a time.

## Voices

`read-along-voice voices` or `GET /voices` lists them. The id's first letter is the language, the second is
`f` (female) or `m` (male).

| Language | Voices | Word times |
| --- | --- | --- |
| American English | `af_heart` (default), `af_alloy`, `af_aoede`, `af_bella`, `af_jessica`, `af_kore`, `af_nicole`, `af_nova`, `af_river`, `af_sarah`, `af_sky`, `am_adam`, `am_echo`, `am_eric`, `am_fenrir`, `am_liam`, `am_michael`, `am_onyx`, `am_puck`, `am_santa` | from the model |
| British English | `bf_alice`, `bf_emma`, `bf_isabella`, `bf_lily`, `bm_daniel`, `bm_fable`, `bm_george`, `bm_lewis` | from the model |
| Spanish | `ef_dora`, `em_alex`, `em_santa` | **estimated** |
| French | `ff_siwis` | **estimated** |
| Hindi | `hf_alpha`, `hf_beta`, `hm_omega`, `hm_psi` | **estimated** |
| Italian | `if_sara`, `im_nicola` | **estimated** |
| Brazilian Portuguese | `pf_dora`, `pm_alex`, `pm_santa` | **estimated** |

**Only English has real word times.** The Kokoro software reports per-word times for English only. For the
other languages the server still returns one timing per word, but they are estimated: it knows exactly when each
sentence-sized piece starts and ends, and spreads the words inside it by their length. The answer says so
(`"timings": "estimated"`). Expect the highlight to wander by a word or two inside long sentences.

Kokoro's Japanese and Chinese voices are not offered: they need extra packages, and `<read-along>` cannot split
text without spaces into words. Mixing voices is not supported.

The voice names come from the list published with the model
([VOICES.md](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)), which also grades their quality.
Only three of them were actually run while building this project: `af_heart` for all measurements, and one
sentence each with British `bm_george` and Spanish `ef_dora`. See [What was tested](#what-was-tested).

## Settings

The server works without any configuration. To change something:

```sh
cp config.example.toml config.toml     # config.toml is ignored by git
```

[`config.example.toml`](config.example.toml) explains every setting in plain words. In short:

| Setting | Default | What it is |
| --- | --- | --- |
| `host` | `"127.0.0.1"` | Where to listen. The default means this computer only. |
| `port` | `8123` | Port. `0` picks any free one. |
| `default_voice` | `"af_heart"` | Voice when a request names none. |
| `default_speed` | `1.0` | 0.5 to 2.0. |
| `default_format` | `"m4a"` | `m4a`, `mp3` or `wav`. |
| `audio_bitrate_kbps` | `64` | Size/quality of M4A and MP3 (about 0.45 MB per minute at 64). |
| `cache_dir` | `"cache"` | Where finished speech is kept (relative to the config file). |
| `cache_max_mb` | `500` | Disk space the cache may use; oldest entries go first. |
| `allowed_origins` | local pages only | Which web pages may call the server from a browser. |
| `api_token` | `""` | Password for the API. Required before `host` may be anything but local. |
| `max_text_chars` | `20000` | Longest text per request. |
| `max_request_bytes` | `262144` | Largest request body. |
| `max_waiting` | `4` | Requests that may queue while one is being spoken. |
| `device` | `"cpu"` | `cpu`, `auto` (NVIDIA GPU if present) or `mps` (Apple GPU; slower than CPU in our test). |
| `allow_downloads` | `true` | May the model and voices be downloaded when missing? `false` = never go online. |
| `preload` | `true` | Load the model at start instead of on the first request. |
| `ffmpeg` | `"ffmpeg"` | The ffmpeg program to use. |
| `serve_demo` | `true` | Serve the demo page at `/demo/`. |
| `log_text` | `false` | Write request text to the log. Off: only its length is logged. |

Command-line options override the file: `./run.sh --port 8200 --host 127.0.0.1 --config other.toml --no-preload`.
Environment variables: `READ_ALONG_VOICE_CONFIG` (path to the config file) and `READ_ALONG_VOICE_TOKEN` (the API
token). A mistake in the file stops the server with a message that names the setting and shows a correct example.

### Using it from another device (an iPad on your Wi-Fi)

```toml
host = "0.0.0.0"
api_token = "paste-a-long-random-string-here"
allowed_origins = ["http://localhost:*", "http://192.168.1.20:*"]   # where your page is served from
```

The server refuses to start on a network address without a token. Send the token as
`Authorization: Bearer <token>`. Read [SECURITY.md](SECURITY.md) first: traffic is not encrypted, so this is
for a home network you trust, or behind an HTTPS proxy. This setup was covered by automated tests only, not
tried from a real second device.

## How accurate are the timings?

Measured with `scripts/measure.py` on three texts (313, 135 and 677 words), voice `af_heart`, speed 1.

**Word count: always right.** For all three texts the server's word list was identical to the list the real
component produces (checked by running the component's own JavaScript). The Python port of the splitting rule
also agrees with the JavaScript on 453 test strings (1,606 words), including 400 randomly generated ones, and
the component running in a real browser reported the same counts for all 453.

**Word starts: usually within a twentieth of a second.**

| Check | 313 words (plain prose) | 135 words (numbers, quotes, dashes) | 677 words (story) |
| --- | --- | --- | --- |
| Where sound really starts after a pause, compared with the reported start | 10 words: sound begins 36 ms after the reported start on average; largest difference 70 ms | 11 words: 45 ms on average; largest 111 ms | 26 words: 45 ms on average; largest 90 ms |
| Compared with a speech recogniser (Whisper "small") listening to the audio: typical (median) difference | 35 ms | 43 ms | 33 ms |
| Share of words within 100 ms / 200 ms of the recogniser | 86% / 96% | 85% / 95% | 86% / 96% |
| Largest difference from the recogniser | 650 ms | 269 ms | 527 ms |

How to read this honestly:

- The times come from the model itself: it decides how long each sound lasts and builds the audio from those
  lengths. They are not guessed afterwards. They are in steps of 12.5 ms.
- The first row is the only direct measurement, and it only covers words that follow a silence (where the start
  of the sound can be found reliably): 47 words in all. There the reported start is consistently a little
  **early**, by about 40 ms, so the highlight moves a moment before the word sounds.
- The recogniser rows are a second opinion, not ground truth. Whisper's own word times are rough. We looked at
  the large disagreements in the first text: in each one Whisper had given a short word ("or", "but",
  "whether") half a second or more, starting it back in a pause or in the previous word. We believe the big
  differences are Whisper's, but we could not prove it for words in the middle of a phrase.
- In the 135-word text Whisper matched only 104 words, because it writes numbers and symbols differently; the
  rest could not be compared.
- A word like `$5.50` is one word to the component and five spoken words ("five dollars and fifty cents"). It
  gets one timing that covers all of them.
- If the model gives no time for a word (none in these 1,125 words) the server fills the gap from the
  neighbouring words and still returns the right count.
- Nobody has listened to these files with a stopwatch: the checks above are by program.
- Not measured: other voices, speeds other than 1, and the estimated timings for non-English voices.
- M4A and MP3 files can be offset by a few hundredths of a second in some players because of how those formats
  begin. We did not measure this.

## How fast is it?

Measured on one machine: an Apple Silicon desktop, running on the CPU (the default), voice `af_heart`.

| What | Time |
| --- | --- |
| Starting the server until it is ready (model already downloaded) | 4 to 6 s (18 s the first time after installing) |
| 95 s of speech (313 words) | 5.9 s, about 16 times faster than real time |
| 68 s of speech (135 words, numbers and symbols) | 3.6 s, about 19 times faster |
| 210 s of speech (677 words) | 12.8 s, about 16 times faster |
| Turning that 210 s into an M4A file | 1.0 s more |
| Apple GPU (`device = "mps"`) on the 313-word text | 8.6 s: slower than the CPU |
| Memory used by the server | about 1.5 GB (English and Spanish loaded) |

M4A at the default 64 kbit/s is about 0.45 MB per minute. We have not measured any other hardware, including
Intel, Linux or NVIDIA GPUs; expect smaller machines to be slower.

## Limits

- **Languages:** real word times for English only; five more languages with estimated times; no Japanese or
  Chinese. See [Voices](#voices).
- **No streaming.** The whole text is spoken before the answer arrives.
- **One request is spoken at a time.** Others wait in a short queue.
- **Pronunciation is the model's.** Unusual names, abbreviations and numbers are read as Kokoro reads them;
  there is no way to give hints yet. Text is spoken as written (Markdown is not interpreted, so links and
  symbols are read out).
- **Word splitting follows `<read-along>` 0.1.0.** If the component changes its rule, this project must follow
  (see [CONTRIBUTING.md](CONTRIBUTING.md)).
- **Python 3.11 or 3.12** (a limit of the packages used). `./run.sh` picks a suitable Python for you.
- **Model licence:** Kokoro-82M is Apache-2.0. The weights are downloaded from Hugging Face on first run and are
  not part of this repository. Some packages the model needs are GPL-licensed; see
  [THIRD_PARTY.md](THIRD_PARTY.md) before you redistribute a bundle.
- **Not affiliated** with, or endorsed by, the authors of Kokoro. This is an independent wrapper.
- **Not for the open internet.** See [SECURITY.md](SECURITY.md).

## What was tested

Automated, run with `uv run --extra dev pytest` (about 1,130 tests, half a minute, no model needed):

- the word and sentence splitter against the component's real output for 453 strings;
- the alignment: every one of those strings through nine kinds of unhelpful model output (punctuation split off,
  one token for a whole sentence, missing times, no times, nonsense times, changed text, no audio and so on),
  checking the count, order and range of every timing;
- settings: every mistake produces a message that names the fix;
- the API with a stand-in model: limits, token, allowed and refused origins, host names, bad input, the cache
  and its size cap, audio links that try to reach other files.

- the agent skill: its header, the copies at the repository root, the text tidying on awkward Markdown, the
  secrets check, the page it writes, and its helper script (start, status, stop, a taken port, a slow or failed
  start, audio in parts) against a stand-in server.

With the real model (`pytest -m slow`): a text with money, dates, quotes and dashes is spoken and checked for
count, order, and sound where the words are and silence in the paragraph pause; plus a round trip through the
server.

In a browser (`scripts/check_demo.mjs`, headless Chromium and Google Chrome on macOS): the demo page speaks,
the highlighted word matches the word at the audio's current time (within one word) in every sample, seeking
works, a repeat comes from the cache, no console errors, no requests to other hosts, no browser-default
controls, every control at least 44 px, light and dark at 1180×820 and 390×844.

The agent skill, by hand on macOS: its helper downloaded the project at the pinned commit into an empty folder,
started the real server, made audio and timings from a Markdown file (58 words, 58 timings), and stopped the
server; `scripts/check_read_aloud_page.mjs` opened the page it wrote from disk in headless Chromium (plays, the
highlight is the spoken word in every sample, no console errors, no requests outside its folder). Not tried:
an agent using the skill in a real chat, Linux, and a first start that downloads the model.

**Not tested:** real Safari, iOS, iPadOS, Firefox or Android; Windows and Linux; Intel Macs; NVIDIA GPUs; a
first run that downloads the model from scratch; the non-English voices beyond one Spanish sentence; 38 of
the 41 voices; the demo page with an API token set; use from a second device; many requests at once; texts
longer than about 700 words in one request; the CI workflow (it has never run on GitHub).

## More

- [SECURITY.md](SECURITY.md): what is and is not protected, and how to report a problem.
- [CONTRIBUTING.md](CONTRIBUTING.md): how to run the tests and where things are.
- [THIRD_PARTY.md](THIRD_PARTY.md): the model, the packages and their licences.
- [CHANGELOG.md](CHANGELOG.md)

MIT licence. Copyright (c) 2026 read-along-voice contributors.
