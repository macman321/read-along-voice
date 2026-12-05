# Security

read-along-voice is a small server meant to run on your own computer and be used by web pages you trust.
This page says what it protects against, what it does not, and how to report a problem.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private reporting instead:
<https://github.com/macman321/read-along-voice/security/advisories/new>. Say what you did, what happened and
what you expected. You should get an answer within a week. Only the latest release is supported.

## What the defaults do

| Risk | What the server does |
| --- | --- |
| Other devices on your network using it | Listens on `127.0.0.1` only. Nothing outside your computer can connect. |
| Opening it to the network by accident | It **refuses to start** on any non-local address unless `api_token` is set (at least 16 characters). |
| A random website using your server from your browser | Cross-site requests are only allowed from the origins in `allowed_origins` (default: pages served from this computer). Any request with an `Origin` that is not on the list is refused with 403 before anything is spoken. `/speak` only accepts `Content-Type: application/json`, which a browser cannot send to another site without asking first. No cookies or credentials are used. |
| A hostile site pointing its own domain at 127.0.0.1 ("DNS rebinding") | While listening on a local address, requests whose `Host` header is not `localhost`, `127.0.0.1` or `[::1]` are refused (421). |
| Very large requests | The body is limited to `max_request_bytes` (256 kB) and the text to `max_text_chars` (20,000). The limit is enforced while reading, not only from the `Content-Length` header. At most `max_waiting` requests queue up; more get "busy, try again". |
| Running commands through request data | ffmpeg is started with a fixed argument list, never through a shell. The only parts that vary are a bitrate number from your config and a file path the server made itself. Audio is passed on standard input. `format` must be exactly `m4a`, `mp3` or `wav`. |
| Reading other files through audio links | `/audio/<name>` only accepts names of the form `<64 hex digits>.<m4a|mp3|wav>`. There are no folders, so there is nothing to climb out of. |
| File names made from request data | Cache files are named after a SHA-256 hash, nothing else. |
| Loading arbitrary files as a "voice" | `voice` must be one of the names on the built-in list. Paths and voice mixes are refused. Voice and model files are loaded with PyTorch's `weights_only=True`. |
| Your text ending up in logs | By default the log has one line per request with the length of the text, the voice and the time taken, never the text. Error answers and error logs do not include the text either. `log_text = true` turns text logging on if you want it. |
| The docs page calling out to the internet | FastAPI's built-in `/docs` page (which loads scripts from a CDN) is turned off. The demo page loads nothing from other hosts and is served with a strict Content-Security-Policy. |

## The API token

When `api_token` is set (in `config.toml` or the `READ_ALONG_VOICE_TOKEN` environment variable), every request
except `GET /health`, the demo page's own files and CORS preflights must carry
`Authorization: Bearer <token>`. Tokens are compared in constant time.

An `<audio>` element cannot send that header, so audio links returned by `/speak` carry a signature instead
(`?sig=...`, an HMAC of the file name made with the token). The signature lets someone fetch that one audio file;
it does not reveal the token and does not work for anything else. Treat a signed link like the audio itself.

## What it does not protect against

- **No encryption.** The server speaks plain HTTP. On `127.0.0.1` that is fine. If you open it to a network,
  the token and your text cross that network unencrypted: put it behind an HTTPS reverse proxy (Caddy, nginx,
  a tunnel) and only then share it. A page served over `https://` cannot call an `http://` server on another
  machine anyway.
- **Other programs and users on the same computer** can reach a server on `127.0.0.1`. Set `api_token` if
  that matters on a shared machine.
- **The cache is not encrypted.** `cache_dir` holds the audio and the word list (so, in effect, the text) of
  everything that was spoken, until it is pushed out by newer entries. The folder is created readable by your
  user only (mode 700). Delete the folder to clear it.
- **Audio links are not secret without a token.** Without `api_token`, anyone who can reach the server and
  knows or guesses the exact text, voice and speed can fetch that audio.
- **No rate limiting** beyond the waiting-queue limit. Someone with the token can keep your CPU busy.
- **It is not hardened for the public internet.** It has had no outside security review. Use it at home, on
  your own machine or a trusted network.
- **Text is spoken as given.** The server does not filter what it is asked to say.

## Network connections the server makes

- **Hugging Face** (`huggingface.co`), only to download the model or a voice that is not on the computer yet.
  Files already downloaded are loaded straight from disk without contacting anyone. The text you send is never
  part of these requests. Set `allow_downloads = false` to forbid them completely.
- Nothing else. There is no telemetry, and Hugging Face's own usage telemetry is switched off.

## Dependencies

Versions are pinned in `uv.lock`. The speech stack (PyTorch, spaCy, transformers and their dependencies) is
large; keep it up to date with `uv lock --upgrade` and re-run the tests, including `pytest -m slow`.
