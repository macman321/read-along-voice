"""Settings: defaults, config.toml, and checks that say how to fix a mistake."""

from __future__ import annotations

import difflib
import ipaddress
import os
import re
from dataclasses import dataclass, field, fields
from pathlib import Path

import tomllib

from .audio import FORMATS
from .voices import is_known_voice

ENV_CONFIG = "READ_ALONG_VOICE_CONFIG"
ENV_TOKEN = "READ_ALONG_VOICE_TOKEN"

DEFAULT_ORIGINS = ["http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"]
MIN_TOKEN_LENGTH = 16
MIN_SPEED, MAX_SPEED = 0.5, 2.0

_ORIGIN = re.compile(r"^(https?)://(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(?::(\d{1,5}|\*))?$")


class ConfigError(ValueError):
    """A mistake in the settings. The message names the setting and the fix."""


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8123
    default_voice: str = "af_heart"
    default_speed: float = 1.0
    default_format: str = "m4a"
    cache_dir: str = "cache"
    cache_max_mb: int = 500
    allowed_origins: list[str] = field(default_factory=lambda: list(DEFAULT_ORIGINS))
    api_token: str = ""
    max_text_chars: int = 20000
    max_request_bytes: int = 262144
    max_waiting: int = 4
    device: str = "cpu"
    allow_downloads: bool = True
    preload: bool = True
    ffmpeg: str = "ffmpeg"
    audio_bitrate_kbps: int = 64
    serve_demo: bool = True
    log_text: bool = False

    # Not settings: where the config came from.
    source: str = field(default="built-in defaults", compare=False)
    base_dir: Path = field(default_factory=Path.cwd, compare=False)

    @property
    def cache_path(self) -> Path:
        path = Path(self.cache_dir).expanduser()
        return path if path.is_absolute() else self.base_dir / path

    @property
    def is_loopback(self) -> bool:
        return is_loopback_host(self.host)

    @property
    def origin_regex(self) -> str | None:
        """One regular expression matching every allowed origin, or None if there are none."""
        if "*" in self.allowed_origins:
            return r".*"
        parts = []
        for origin in self.allowed_origins:
            scheme, host, port = _ORIGIN.match(origin).groups()  # type: ignore[union-attr]
            pattern = re.escape(f"{scheme}://{host.lower()}")
            if port == "*":
                pattern += r"(?::\d{1,5})?"
            elif port:
                pattern += re.escape(f":{port}")
            parts.append(pattern)
        return "^(?:" + "|".join(parts) + ")$" if parts else None

    def origin_allowed(self, origin: str) -> bool:
        pattern = self.origin_regex
        return bool(pattern and re.match(pattern, origin.lower()))


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


_SETTINGS = {f.name: f for f in fields(Config) if f.name not in ("source", "base_dir")}


def _fail(name: str, problem: str, example: str, got: object) -> ConfigError:
    return ConfigError(f"Setting '{name}' {problem}. Example: {name} = {example}. You wrote: {got!r}.")


def _whole(name: str, value: object, low: int, high: int, example: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise _fail(name, f"must be a whole number from {low} to {high}", example, value)
    return value


def _flag(name: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise _fail(name, "must be true or false (no quotes)", "true", value)
    return value


def _text(name: str, value: object, example: str) -> str:
    if not isinstance(value, str):
        raise _fail(name, "must be text in quotes", example, value)
    return value


def validate(config: Config) -> Config:
    """Check every setting. Raises ConfigError with a message that says what to change."""
    c = config
    _text("host", c.host, '"127.0.0.1"')
    if not c.host.strip() or any(ch.isspace() for ch in c.host):
        raise _fail("host", "must be an address without spaces", '"127.0.0.1"', c.host)
    _whole("port", c.port, 0, 65535, "8123")

    _text("default_voice", c.default_voice, '"af_heart"')
    if not is_known_voice(c.default_voice):
        raise _fail("default_voice", "is not a voice this server knows (run: read-along-voice voices)", '"af_heart"', c.default_voice)
    if isinstance(c.default_speed, bool) or not isinstance(c.default_speed, (int, float)) or not MIN_SPEED <= c.default_speed <= MAX_SPEED:
        raise _fail("default_speed", f"must be a number from {MIN_SPEED} to {MAX_SPEED}", "1.0", c.default_speed)
    c.default_speed = float(c.default_speed)
    if c.default_format not in FORMATS:
        raise _fail("default_format", 'must be "m4a", "mp3" or "wav"', '"m4a"', c.default_format)

    _text("cache_dir", c.cache_dir, '"cache"')
    if not c.cache_dir.strip():
        raise _fail("cache_dir", "must name a folder", '"cache"', c.cache_dir)
    _whole("cache_max_mb", c.cache_max_mb, 1, 1_000_000, "500")

    if not isinstance(c.allowed_origins, list) or not all(isinstance(o, str) for o in c.allowed_origins):
        raise _fail("allowed_origins", "must be a list of addresses in quotes", '["http://localhost:*"]', c.allowed_origins)
    cleaned = []
    for origin in c.allowed_origins:
        origin = origin.strip()
        if origin == "*":
            cleaned.append(origin)
            continue
        if not _ORIGIN.match(origin.rstrip("/")):
            raise ConfigError(
                f"Setting 'allowed_origins' has an entry that is not a web origin: {origin!r}. "
                'An origin is the start of an address with no path, like "https://example.com" or '
                '"http://localhost:*" (the * means any port). Remove the path or fix the entry.'
            )
        cleaned.append(origin.rstrip("/"))
    c.allowed_origins = cleaned

    _text("api_token", c.api_token, '"a-long-random-string"')
    if c.api_token and len(c.api_token) < MIN_TOKEN_LENGTH:
        raise ConfigError(
            f"Setting 'api_token' is too short ({len(c.api_token)} characters). Use at least {MIN_TOKEN_LENGTH}. "
            'Make one with: python3 -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    if not c.is_loopback and not c.api_token:
        raise ConfigError(
            f"Refusing to start: host is {c.host!r}, which other devices can reach, but no api_token is set. "
            "Anyone on your network could then use this server. Either set host = \"127.0.0.1\" "
            "(this computer only), or set api_token in config.toml (or the READ_ALONG_VOICE_TOKEN "
            'environment variable). Make a token with: python3 -c "import secrets; print(secrets.token_urlsafe(32))"'
        )

    _whole("max_text_chars", c.max_text_chars, 1, 1_000_000, "20000")
    _whole("max_request_bytes", c.max_request_bytes, 1024, 64_000_000, "262144")
    if c.max_request_bytes < c.max_text_chars:
        raise ConfigError(
            f"Setting 'max_request_bytes' ({c.max_request_bytes}) is smaller than 'max_text_chars' "
            f"({c.max_text_chars}), so the longest allowed text could never be sent. "
            f"Raise max_request_bytes to at least {c.max_text_chars * 4 + 1024}, or lower max_text_chars."
        )
    _whole("max_waiting", c.max_waiting, 0, 1000, "4")
    if c.device not in ("cpu", "auto", "mps", "cuda"):
        raise _fail("device", 'must be "cpu", "auto", "mps" or "cuda"', '"cpu"', c.device)
    _flag("allow_downloads", c.allow_downloads)
    _flag("preload", c.preload)
    _text("ffmpeg", c.ffmpeg, '"ffmpeg"')
    _whole("audio_bitrate_kbps", c.audio_bitrate_kbps, 16, 192, "64")
    _flag("serve_demo", c.serve_demo)
    _flag("log_text", c.log_text)
    return c


def find_config_file(explicit: str | os.PathLike | None = None) -> Path | None:
    """The config file to use: --config, then $READ_ALONG_VOICE_CONFIG, then ./config.toml."""
    chosen = explicit or os.environ.get(ENV_CONFIG)
    if chosen:
        path = Path(chosen).expanduser()
        if not path.is_file():
            raise ConfigError(
                f"Config file not found: {path}. Check the path, or make one with: cp config.example.toml config.toml"
            )
        return path
    path = Path.cwd() / "config.toml"
    return path if path.is_file() else None


def load_config(path: str | os.PathLike | None = None, overrides: dict | None = None) -> Config:
    """Read settings. With no file, the defaults are used."""
    file = find_config_file(path)
    data: dict = {}
    if file is not None:
        try:
            data = tomllib.loads(file.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as error:
            raise ConfigError(
                f"{file} is not valid TOML: {error}. Text needs double quotes, true/false and numbers do not, "
                "and lists use [square brackets]. Compare the line with config.example.toml."
            ) from None
        except (OSError, UnicodeDecodeError) as error:
            raise ConfigError(f"{file} could not be read ({error}). Check that the file exists and is saved as UTF-8.") from None
    for name in data:
        if name not in _SETTINGS:
            close = difflib.get_close_matches(name, _SETTINGS, n=1)
            hint = f" Did you mean '{close[0]}'?" if close else ""
            raise ConfigError(
                f"Unknown setting '{name}' in {file}.{hint} The settings are listed in config.example.toml; "
                "remove or rename this line."
            )
    config = Config(**data)
    if file is not None:
        config.source = str(file)
        config.base_dir = file.resolve().parent
    token = os.environ.get(ENV_TOKEN)
    if token:
        config.api_token = token
    for name, value in (overrides or {}).items():
        if value is not None:
            setattr(config, name, value)
    return validate(config)
