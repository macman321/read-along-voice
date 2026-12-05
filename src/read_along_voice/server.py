"""The HTTP API: POST /speak, GET /voices, GET /health, GET /audio/<hash>.<format>."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware

from . import __version__
from .audio import FORMATS, AudioError, write_audio
from .cache import Cache, cache_key
from .config import MAX_SPEED, MIN_SPEED, Config
from .engine import EngineError
from .synth import Engine, synthesize
from .voices import all_voices, describe, is_known_voice
from .words import tokenize

log = logging.getLogger("read_along_voice")

LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1"}

DEMO_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "media-src 'self' blob: data: http://127.0.0.1:* http://localhost:*; "
    "connect-src 'self' http://127.0.0.1:* http://localhost:*; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)


def error(status: int, code: str, message: str, headers: dict | None = None, **extra) -> JSONResponse:
    """Every error has the same shape: a short code and a sentence that says how to fix it."""
    return JSONResponse({"error": code, "message": message, **extra}, status_code=status, headers=headers)


def demo_directory() -> Path | None:
    here = Path(__file__).resolve().parent
    for candidate in (here / "demo", here.parent.parent / "demo"):
        if (candidate / "index.html").is_file():
            return candidate
    return None


def _host_name(header: str) -> str:
    """'127.0.0.1:8123' -> '127.0.0.1', '[::1]:8123' -> '::1'."""
    header = header.strip().lower()
    if header.startswith("["):
        return header[1:].split("]", 1)[0]
    return header.rsplit(":", 1)[0] if ":" in header else header


def create_app(config: Config, engine: Engine, installed_voices=None) -> FastAPI:
    """Build the web app. `engine` does the speaking; tests pass a fake one."""
    # No /docs or /openapi.json: the built-in docs page loads scripts from a CDN.
    app = FastAPI(title="read-along-voice", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    cache = Cache(config.cache_path, config.cache_max_mb * 1024 * 1024)
    token = config.api_token
    work = threading.Lock()  # one synthesis at a time
    waiting = threading.BoundedSemaphore(config.max_waiting + 1)
    app.state.cache = cache
    app.state.config = config

    def signature(name: str) -> str:
        return hmac.new(token.encode(), name.encode(), hashlib.sha256).hexdigest()[:40]

    def has_token(request: Request) -> bool:
        header = request.headers.get("authorization", "")
        scheme, _, given = header.partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(given.strip().encode(), token.encode())

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # 1. Only answer to the names this server is known by. A web page on
        #    another site cannot point its own domain name at 127.0.0.1 and
        #    talk to us that way ("DNS rebinding").
        if config.is_loopback and _host_name(request.headers.get("host", "")) not in LOOPBACK_NAMES:
            return error(
                421, "bad_host",
                "This server only answers to localhost or 127.0.0.1. Open it as http://127.0.0.1:<port>/ instead.",
            )  # fmt: skip
        # 2. A browser page from an origin that is not on the list gets nothing.
        origin = request.headers.get("origin")
        if origin and origin != "null":
            same = urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower()
            if not same and not config.origin_allowed(origin):
                return error(
                    403, "origin_not_allowed",
                    f"Pages from {origin} may not use this server. To allow them, add \"{origin}\" to "
                    "allowed_origins in config.toml and start the server again.",
                )  # fmt: skip
        elif origin == "null" and "*" not in config.allowed_origins:
            return error(
                403, "origin_not_allowed",
                "Pages opened straight from a file may not use this server. Open the page through a web "
                "server instead, for example the built-in demo at /demo/.",
            )  # fmt: skip
        # 3. The token, when one is set. /health stays open so a page can tell
        #    "not running" from "needs a token". Preflight requests carry no token by design.
        path = request.url.path
        open_path = path == "/health" or path == "/" or path.startswith("/demo")
        if token and request.method != "OPTIONS" and not open_path:
            signed = path.startswith("/audio/") and hmac.compare_digest(
                request.query_params.get("sig", "").encode(), signature(path[len("/audio/") :]).encode()
            )
            if not signed and not has_token(request):
                return error(
                    401, "token_required",
                    "This server needs its API token. Send the header 'Authorization: Bearer <token>' with the "
                    "api_token from config.toml.",
                    headers={"WWW-Authenticate": "Bearer"},
                )  # fmt: skip
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if path.startswith("/demo"):
            response.headers.setdefault("Content-Security-Policy", DEMO_CSP)
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    # Added last so it wraps everything: error answers also carry the CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if "*" in config.allowed_origins else [],
        allow_origin_regex=None if "*" in config.allowed_origins else config.origin_regex,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
        max_age=600,
    )

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "name": "read-along-voice",
            "version": __version__,
            "model": "hexgrad/Kokoro-82M",
            "model_loaded": bool(getattr(engine, "loaded", True)),
            "auth_required": bool(token),
            "max_text_chars": config.max_text_chars,
        }

    @app.get("/voices")
    def voices():
        installed = None
        try:
            installed = installed_voices() if installed_voices else None
        except Exception:
            installed = None
        out = []
        for voice in all_voices():
            if installed is not None:
                voice["installed"] = voice["id"] in installed
            out.append(voice)
        return {
            "default": config.default_voice,
            "voices": out,
            "note": "Word times come from the model for English voices. For other languages they are "
            "estimated from the length of each word, so the highlight is only roughly in step.",
        }

    async def read_body(request: Request) -> bytes | JSONResponse:
        limit = config.max_request_bytes
        too_big = error(
            413, "request_too_large",
            f"The request is larger than {limit} bytes. Send less text at a time, or raise max_request_bytes in config.toml.",
        )  # fmt: skip
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    return too_big
            except ValueError:
                return error(400, "bad_request", "The Content-Length header is not a number.")
        body = bytearray()
        async for piece in request.stream():
            body += piece
            if len(body) > limit:
                return too_big
        return bytes(body)

    def parse(body: bytes) -> dict | JSONResponse:
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return error(400, "bad_json", 'The request body is not valid JSON. Send something like {"text": "Hello there."}.')
        if not isinstance(data, dict):
            return error(400, "bad_json", 'The request body must be a JSON object, like {"text": "Hello there."}.')
        text = data.get("text")
        if not isinstance(text, str):
            return error(400, "text_missing", 'Add the text to speak: {"text": "Hello there."}. "text" must be a string.')
        if len(text) > config.max_text_chars:
            return error(
                413, "text_too_long",
                f"The text is {len(text)} characters; the limit is {config.max_text_chars}. Send it in parts "
                "(for example a chapter at a time), or raise max_text_chars in config.toml.",
                limit=config.max_text_chars,
            )  # fmt: skip
        if "\x00" in text:
            return error(400, "bad_text", "The text contains a NUL character. Remove it and try again.")
        if not tokenize(text):
            return error(400, "no_words", "The text has no words to speak. Send some text with letters or digits in it.")
        voice = data.get("voice", config.default_voice)
        if voice is None or voice == "":
            voice = config.default_voice
        if not is_known_voice(voice):
            return error(
                400, "unknown_voice",
                f"Unknown voice {str(voice)[:40]!r}. Ask GET /voices for the list, or leave \"voice\" out to use "
                f"{config.default_voice}.",
            )  # fmt: skip
        speed = data.get("speed", config.default_speed)
        if speed is None:
            speed = config.default_speed
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not MIN_SPEED <= speed <= MAX_SPEED:
            return error(400, "bad_speed", f'"speed" must be a number from {MIN_SPEED} to {MAX_SPEED}. 1 is normal speed.')
        fmt = data.get("format", config.default_format) or config.default_format
        if not isinstance(fmt, str) or fmt not in FORMATS:
            return error(400, "bad_format", '"format" must be "m4a", "mp3" or "wav".')
        deliver = data.get("audio", "url") or "url"
        if deliver not in ("url", "base64"):
            return error(400, "bad_audio", '"audio" must be "url" (a link to the file) or "base64" (the file inside the answer).')
        return {"text": text, "voice": voice, "speed": round(float(speed), 3), "format": fmt, "audio": deliver}

    def make(job: dict, key: str) -> tuple[dict, bool]:
        """Speak and store. Runs in a worker thread, one at a time."""
        with work:
            hit = cache.get(key, job["format"])  # someone may have just made it
            if hit:
                return hit, True
            started = time.monotonic()
            speech = synthesize(job["text"], job["voice"], job["speed"], engine)
            final = cache.audio_path(key, job["format"])
            temporary = final.with_name(f"{key}.{os.getpid()}.tmp")
            try:
                write_audio(
                    speech.audio, speech.sample_rate, temporary, job["format"], config.ffmpeg, config.audio_bitrate_kbps
                )
                os.replace(temporary, final)
            finally:
                temporary.unlink(missing_ok=True)
            meta = {
                "duration": speech.duration,
                "words": speech.words,
                "voice": job["voice"],
                "speed": job["speed"],
                "format": job["format"],
                "timings": speech.timings,
                "estimated_words": speech.estimated_words,
            }
            cache.put(key, job["format"], meta)
            took = time.monotonic() - started
            log.info(
                "spoke %d characters, %d words, voice %s, speed %s, %s: %.1f s of audio in %.1f s",
                len(job["text"]), len(speech.words), job["voice"], job["speed"], job["format"], speech.duration, took,
            )  # fmt: skip
            if config.log_text:
                log.info("text: %s", job["text"])
            return meta, False

    @app.post("/speak")
    async def speak(request: Request):
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "application/json":
            return error(415, "json_required", "Send the request as JSON with the header 'Content-Type: application/json'.")
        body = await read_body(request)
        if isinstance(body, JSONResponse):
            return body
        job = parse(body)
        if isinstance(job, JSONResponse):
            return job
        key = cache_key(job["text"], job["voice"], job["speed"], job["format"])
        meta = cache.get(key, job["format"])
        cached = meta is not None
        if meta is None:
            if not waiting.acquire(blocking=False):
                return error(
                    503, "busy", "The voice server is busy with other requests. Try again in a few seconds.",
                    headers={"Retry-After": "5"},
                )  # fmt: skip
            try:
                meta, cached = await run_in_threadpool(make, job, key)
            except (EngineError, AudioError) as problem:
                return error(503, "cannot_speak", str(problem))
            except ValueError as problem:
                return error(400, "bad_text", str(problem))
            except Exception as problem:  # never leak details or the text
                log.error("speaking failed: %s", type(problem).__name__)
                return error(
                    500, "speech_failed",
                    "The voice model failed on this text. Try again; if it keeps happening, try a shorter text "
                    "and look at the server's terminal for the error name.",
                )  # fmt: skip
            finally:
                waiting.release()
        name = f"{key}.{job['format']}"
        path = f"/audio/{name}" + (f"?sig={signature(name)}" if token else "")
        answer = {
            "audio_url": str(request.base_url).rstrip("/") + path,
            "audio_path": path,
            "mime": FORMATS[job["format"]],
            "duration": meta["duration"],
            "words": meta["words"],
            "word_count": len(meta["words"]),
            "voice": job["voice"],
            "speed": job["speed"],
            "format": job["format"],
            "timings": meta.get("timings", "model"),
            "cached": cached,
        }
        if answer["timings"] != "model":
            answer["timings_note"] = (
                f"The voice '{job['voice']}' ({describe(job['voice'])['language']}) has no word times from the "
                "model, so they were estimated from word lengths. The highlight will be roughly, not exactly, in step."
                if describe(job["voice"])["timings"] != "model"
                else "The model gave no usable word times for most of this text, so they were estimated."
            )
        if job["audio"] == "base64":
            file = cache.resolve(name)
            if file is None:
                return error(500, "speech_failed", "The audio file disappeared from the cache. Try again.")
            answer["audio_base64"] = base64.b64encode(file.read_bytes()).decode("ascii")
        return answer

    @app.get("/audio/{name}")
    def audio(name: str):
        file = cache.resolve(name)  # accepts only "<64 hex digits>.<format>": no folders, no dots, no traversal
        if file is None:
            return error(404, "audio_not_found", "No such audio file. It may have been cleared from the cache; call /speak again.")
        return FileResponse(
            file,
            media_type=FORMATS[name.rsplit(".", 1)[1]],
            headers={"Cache-Control": "private, max-age=3600", "Content-Disposition": "inline"},
        )

    demo = demo_directory() if config.serve_demo else None

    @app.get("/")
    def root():
        if demo:
            return RedirectResponse("/demo/")
        return {"name": "read-along-voice", "version": __version__, "endpoints": ["POST /speak", "GET /voices", "GET /health"]}

    if demo:
        app.mount("/demo", StaticFiles(directory=demo, html=True), name="demo")

    @app.exception_handler(404)
    async def not_found(request: Request, _):
        return error(404, "not_found", "Nothing here. The API is POST /speak, GET /voices and GET /health.")

    @app.exception_handler(405)
    async def wrong_method(request: Request, _):
        return error(405, "wrong_method", "Wrong HTTP method. Use POST for /speak, GET for /voices and /health.")

    return app

