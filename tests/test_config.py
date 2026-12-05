"""Settings: defaults are safe, and a mistake produces a message that says how to fix it."""

import pytest

from read_along_voice.config import Config, ConfigError, load_config, validate


def write(tmp_path, body):
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_defaults_are_safe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    monkeypatch.delenv("READ_ALONG_VOICE_CONFIG", raising=False)
    c = load_config()
    assert c.host == "127.0.0.1" and c.port == 8123
    assert c.is_loopback
    assert c.api_token == ""
    assert c.log_text is False
    assert c.source == "built-in defaults"
    assert c.origin_allowed("http://localhost:5173")
    assert c.origin_allowed("http://127.0.0.1")
    assert c.origin_allowed("http://[::1]:8000")
    assert not c.origin_allowed("https://example.com")
    assert not c.origin_allowed("http://localhost.evil.example")
    assert not c.origin_allowed("http://localhost:1234.evil.example")
    assert not c.origin_allowed("https://localhost:8000")


def test_the_example_file_loads_and_equals_the_defaults(tmp_path, monkeypatch):
    from pathlib import Path

    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    example = Path(__file__).parent.parent / "config.example.toml"
    c = load_config(example)
    assert c == Config()
    assert c.cache_path == example.resolve().parent / "cache"


def test_values_are_read_and_cache_dir_is_relative_to_the_file(tmp_path, monkeypatch):
    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    path = write(tmp_path, 'port = 9000\ndefault_voice = "bm_george"\ncache_dir = "c"\nallowed_origins = ["https://example.com/"]\n')
    c = load_config(path)
    assert c.port == 9000 and c.default_voice == "bm_george"
    assert c.cache_path == tmp_path.resolve() / "c"
    assert c.origin_allowed("https://example.com")
    assert not c.origin_allowed("http://localhost:3000")


def test_command_line_overrides_and_env_token(tmp_path, monkeypatch):
    monkeypatch.setenv("READ_ALONG_VOICE_TOKEN", "t" * 32)
    path = write(tmp_path, "port = 9000\n")
    c = load_config(path, {"port": 9001, "host": None})
    assert c.port == 9001 and c.host == "127.0.0.1" and c.api_token == "t" * 32


def test_env_names_the_config_file(tmp_path, monkeypatch):
    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    path = write(tmp_path, "port = 9100\n")
    monkeypatch.setenv("READ_ALONG_VOICE_CONFIG", str(path))
    assert load_config().port == 9100


BAD = [
    ("port = 99999", "'port' must be a whole number from 0 to 65535", "port = 8123"),
    ('port = "8123"', "'port' must be a whole number", "port = 8123"),
    ("port = true", "'port' must be a whole number", "port = 8123"),
    ('default_voice = "bob"', "'default_voice' is not a voice", "read-along-voice voices"),
    ('default_voice = "../../etc/passwd"', "'default_voice' is not a voice", "af_heart"),
    ("default_speed = 9", "'default_speed' must be a number from 0.5 to 2.0", "default_speed = 1.0"),
    ('default_format = "ogg"', "'default_format' must be", '"m4a"'),
    ("cache_max_mb = 0", "'cache_max_mb' must be a whole number from 1", "cache_max_mb = 500"),
    ('allowed_origins = "http://localhost"', "'allowed_origins' must be a list", '["http://localhost:*"]'),
    ('allowed_origins = ["example.com"]', "not a web origin: 'example.com'", "https://example.com"),
    ('allowed_origins = ["https://example.com/app"]', "not a web origin", "Remove the path"),
    ('api_token = "short"', "'api_token' is too short (5 characters)", "secrets.token_urlsafe"),
    ("max_text_chars = 0", "'max_text_chars' must be a whole number", "max_text_chars = 20000"),
    ("max_text_chars = 500000", "'max_request_bytes' (262144) is smaller", "Raise max_request_bytes"),
    ('device = "gpu"', "'device' must be", '"cpu"'),
    ('log_text = "yes"', "'log_text' must be true or false", "log_text = true"),
    ('preload = 1', "'preload' must be true or false", "preload = true"),
    ("prot = 8123", "Unknown setting 'prot'", "Did you mean 'port'?"),
    ("colour = 1", "Unknown setting 'colour'", "config.example.toml"),
    ("port = ", "is not valid TOML", "config.example.toml"),
    ('host = "my host"', "'host' must be an address without spaces", '"127.0.0.1"'),
]


@pytest.mark.parametrize("body, problem, fix", BAD, ids=[b[0] for b in BAD])
def test_mistakes_say_what_is_wrong_and_how_to_fix_it(tmp_path, monkeypatch, body, problem, fix):
    monkeypatch.delenv("READ_ALONG_VOICE_TOKEN", raising=False)
    with pytest.raises(ConfigError) as caught:
        load_config(write(tmp_path, body + "\n"))
    message = str(caught.value)
    assert problem in message
    assert fix in message


def test_missing_config_file_says_how_to_make_one(tmp_path):
    with pytest.raises(ConfigError, match="cp config.example.toml config.toml"):
        load_config(tmp_path / "nope.toml")


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "::", "example.com"])
def test_refuses_a_reachable_host_without_a_token(host):
    with pytest.raises(ConfigError) as caught:
        validate(Config(host=host))
    message = str(caught.value)
    assert "Refusing to start" in message and "api_token" in message and "127.0.0.1" in message


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20"])
def test_allows_a_reachable_host_with_a_token(host):
    assert validate(Config(host=host, api_token="x" * 32)).host == host


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.0.2"])
def test_loopback_hosts_need_no_token(host):
    assert validate(Config(host=host)).is_loopback


def test_wildcard_origin_is_possible_but_explicit():
    c = validate(Config(allowed_origins=["*"]))
    assert c.origin_allowed("https://anything.example")
