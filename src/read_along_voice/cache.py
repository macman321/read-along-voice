"""A small on-disk cache of finished speech.

Each entry is two files named after a SHA-256 hash and nothing else:
``<hash>.<format>`` (the audio) and ``<hash>.json`` (the word timings). File
names never contain anything from a request.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

from .audio import FORMATS

# Bump when the audio or timings for the same input would come out different.
CACHE_VERSION = 1

AUDIO_NAME = re.compile(r"^[0-9a-f]{64}\.(?:%s)$" % "|".join(FORMATS))


def cache_key(text: str, voice: str, speed: float, fmt: str) -> str:
    payload = json.dumps([CACHE_VERSION, text, voice, round(float(speed), 3), fmt], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8", "surrogatepass")).hexdigest()


class Cache:
    def __init__(self, directory: Path, max_bytes: int):
        self.directory = Path(directory)
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)  # the cache holds what was read; keep it to this user
        except OSError:
            pass

    def audio_path(self, key: str, fmt: str) -> Path:
        return self.directory / f"{key}.{fmt}"

    def meta_path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def resolve(self, name: str) -> Path | None:
        """The file for an audio name from a URL, or None. Only '<64 hex>.<format>' is accepted."""
        if not isinstance(name, str) or not AUDIO_NAME.match(name):
            return None
        path = self.directory / name
        return path if path.is_file() else None

    def get(self, key: str, fmt: str) -> dict | None:
        audio, meta = self.audio_path(key, fmt), self.meta_path(key)
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
            if not audio.is_file() or not isinstance(data.get("words"), list):
                return None
            os.utime(audio)  # mark as recently used
            os.utime(meta)
            return data
        except (OSError, ValueError):
            return None

    def put(self, key: str, fmt: str, meta: dict) -> None:
        """Store the timings for audio already written to audio_path(key, fmt), then trim."""
        temporary = self.directory / f"{key}.json.tmp"
        temporary.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.meta_path(key))
        self.trim(keep=key)

    def size(self) -> int:
        return sum(p.stat().st_size for p in self._files())

    def _files(self) -> list[Path]:
        try:
            return [p for p in self.directory.iterdir() if p.is_file() and re.match(r"^[0-9a-f]{64}\.", p.name)]
        except OSError:
            return []

    def trim(self, keep: str | None = None) -> int:
        """Delete the least recently used entries until the cache fits. Returns how many were removed."""
        with self._lock:
            entries: dict[str, list[Path]] = {}
            for p in self._files():
                entries.setdefault(p.name[:64], []).append(p)
            sized = []
            for key, files in entries.items():
                try:
                    sized.append((max(f.stat().st_mtime for f in files), key, sum(f.stat().st_size for f in files)))
                except OSError:
                    continue
            total = sum(size for _, _, size in sized)
            removed = 0
            for _, key, size in sorted(sized):
                if total <= self.max_bytes:
                    break
                if key == keep:
                    continue  # never delete the entry that is being returned right now
                for f in entries[key]:
                    f.unlink(missing_ok=True)
                total -= size
                removed += 1
            return removed
