"""Command line: `read-along-voice serve`, `read-along-voice speak`, `read-along-voice voices`."""

from __future__ import annotations

import argparse
import errno
import json
import logging
import socket
import sys
import time
import warnings
from pathlib import Path

from . import __version__
from .audio import FORMATS, AudioError, write_audio
from .config import MAX_SPEED, MIN_SPEED, Config, ConfigError, load_config
from .voices import all_voices, is_known_voice

log = logging.getLogger("read_along_voice")


def _quiet_libraries() -> None:
    """The model libraries print warnings that mean nothing to someone running a server."""
    warnings.filterwarnings("ignore", category=UserWarning)
    warnings.filterwarnings("ignore", category=FutureWarning)
    try:
        from loguru import logger

        logger.remove()
        logger.add(sys.stderr, level="ERROR")
    except Exception:
        pass


def _free_port(host: str) -> int:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _port_problem(host: str, port: int) -> str | None:
    """None if we can listen on host:port, else a sentence saying what to do."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.bind((host, port))
        return None
    except OSError as problem:
        if problem.errno == errno.EADDRINUSE:
            try:
                free = next(p for p in range(port + 1, min(port + 50, 65535)) if _port_problem(host, p) is None)
            except StopIteration:
                free = _free_port(host)
            return (
                f"Port {port} is already in use by another program. Start on a free one with:\n"
                f"    ./run.sh --port {free}\n"
                f"or set port = {free} in config.toml. (port = 0 picks a free port every time.)"
            )
        if problem.errno in (errno.EACCES, errno.EPERM):
            return f"Not allowed to listen on port {port}. Use a port above 1024, for example: ./run.sh --port 8123"
        return (
            f"Cannot listen on {host}:{port} ({problem.strerror or problem}). Check the 'host' setting: "
            'use "127.0.0.1" for this computer only.'
        )


def _engine(config: Config):
    from .engine import KokoroEngine

    _quiet_libraries()
    return KokoroEngine(device=config.device, allow_downloads=config.allow_downloads)


def cmd_serve(args) -> int:
    config = load_config(args.config, {"host": args.host, "port": args.port, "preload": False if args.no_preload else None})
    if config.port == 0:
        config.port = _free_port(config.host)
    problem = _port_problem(config.host, config.port)
    if problem:
        print(problem, file=sys.stderr)
        return 2

    import uvicorn

    from .engine import EngineError
    from .server import create_app

    # Our own lines at INFO; libraries (which log every web request they make) only on warnings.
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    log.setLevel(logging.INFO)
    engine = _engine(config)
    shown = f"[{config.host}]" if ":" in config.host else config.host
    address = f"http://{shown}:{config.port}"
    print(f"read-along-voice {__version__}  (settings: {config.source})")
    if config.preload:
        print("Loading the voice model (the first time this may download about 330 MB)...", flush=True)
        started = time.monotonic()
        try:
            engine.warm_up(config.default_voice)
        except EngineError as error:
            print(str(error), file=sys.stderr)
            return 2
        print(f"Model ready in {time.monotonic() - started:.1f} s.")
    app = create_app(config, engine, installed_voices=engine.installed_voices)
    print(f"Listening on {address}" + ("   (demo: " + address + "/demo/)" if config.serve_demo else ""))
    if not config.is_loopback:
        print("Other devices can reach this server. Every request needs the API token.")
    print("Press Ctrl+C to stop.", flush=True)
    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        log_level="warning",
        access_log=False,  # the app logs one line per spoken request itself, without the text
        server_header=False,
    )
    return 0


def cmd_speak(args) -> int:
    config = load_config(args.config)
    voice = args.voice or config.default_voice
    speed = config.default_speed if args.speed is None else args.speed
    fmt = args.format or config.default_format
    if not is_known_voice(voice):
        print(f"Unknown voice '{voice}'. See the list with: read-along-voice voices", file=sys.stderr)
        return 2
    if not MIN_SPEED <= speed <= MAX_SPEED:
        print(f"--speed must be from {MIN_SPEED} to {MAX_SPEED}. 1 is normal speed.", file=sys.stderr)
        return 2
    if args.input == "-":
        text, stem = sys.stdin.read(), "speech"
    else:
        source = Path(args.input)
        try:
            text, stem = source.read_text(encoding="utf-8"), source.stem
        except FileNotFoundError:
            print(f"File not found: {source}. Check the path.", file=sys.stderr)
            return 2
        except UnicodeDecodeError:
            print(f"{source} is not UTF-8 text. Save it as plain UTF-8 text and try again.", file=sys.stderr)
            return 2
    # "-o out/" or an existing folder: out/<input name>.m4a. "-o out": out.m4a.
    target = args.output or "."
    if target.endswith(("/", "\\")) or Path(target).is_dir():
        base = Path(target) / stem
    else:
        base = Path(target)
        if base.suffix.lstrip(".") in FORMATS or base.suffix == ".json":
            base = base.with_suffix("")
    base.parent.mkdir(parents=True, exist_ok=True)

    from .engine import EngineError
    from .synth import synthesize

    try:
        started = time.monotonic()
        speech = synthesize(text, voice, speed, _engine(config))
        audio_file = base.with_name(base.name + "." + fmt)
        write_audio(speech.audio, speech.sample_rate, audio_file, fmt, config.ffmpeg, args.bitrate or config.audio_bitrate_kbps)
    except (EngineError, AudioError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    json_file = base.with_name(base.name + ".json")
    # Same layout the <read-along> demo reads: text, src, words.
    json_file.write_text(
        json.dumps(
            {
                "text": text,
                "src": audio_file.name,
                "duration": speech.duration,
                "voice": voice,
                "speed": speed,
                "format": fmt,
                "timings": speech.timings,
                "words": speech.words,
            },
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"{len(speech.words)} words, {speech.duration:.1f} s of audio in {time.monotonic() - started:.1f} s "
        f"(timings: {speech.timings})\n{audio_file}\n{json_file}"
    )
    return 0


def cmd_voices(args) -> int:
    for v in all_voices():
        print(f"{v['id']:<14}{v['language']:<22}{v['gender']:<8}word times: {v['timings']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="read-along-voice",
        description="Local speech with word timings for the <read-along> web component.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="start the local server")
    serve.add_argument("--config", help="path to a config.toml (default: ./config.toml if it exists)")
    serve.add_argument("--host", help="address to listen on (default 127.0.0.1)")
    serve.add_argument("--port", type=int, help="port to listen on (default 8123; 0 = any free port)")
    serve.add_argument("--no-preload", action="store_true", help="load the model on the first request instead of at start")
    serve.set_defaults(run=cmd_serve)

    speak = sub.add_parser("speak", help="turn a text file into an audio file plus word timings")
    speak.add_argument("input", help="a UTF-8 text file, or - to read from standard input")
    speak.add_argument("-o", "--output", help='where to write: "out/" (a folder) or "out" (writes out.m4a and out.json)')
    speak.add_argument("--voice", help="voice id (see: read-along-voice voices)")
    speak.add_argument("--speed", type=float, help="0.5 to 2.0, 1 is normal")
    speak.add_argument("--format", choices=sorted(FORMATS), help="audio format (default m4a)")
    speak.add_argument("--bitrate", type=int, help="m4a/mp3 quality in kbit/s, 16 to 192 (default 64)")
    speak.add_argument("--config", help="path to a config.toml")
    speak.set_defaults(run=cmd_speak)

    voices = sub.add_parser("voices", help="list the voices")
    voices.set_defaults(run=cmd_voices)

    args = parser.parse_args(argv)
    if not getattr(args, "run", None):
        parser.print_help()
        return 0
    try:
        return args.run(args)
    except ConfigError as error:
        print(f"Configuration problem: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
