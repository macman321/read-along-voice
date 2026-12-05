"""Write audio files. WAV needs nothing extra; M4A and MP3 are made with ffmpeg."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

FORMATS = {
    "m4a": "audio/mp4",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}

# Fixed ffmpeg arguments for each format. Nothing from a request is ever put
# on the command line: the only things that vary are file paths the server
# made up itself.
_ENCODER_ARGS = {
    "m4a": ["-c:a", "aac", "-movflags", "+faststart", "-f", "mp4"],
    "mp3": ["-c:a", "libmp3lame", "-f", "mp3"],
}
MIN_BITRATE, MAX_BITRATE, DEFAULT_BITRATE = 16, 192, 64  # kbit/s


class AudioError(RuntimeError):
    """A problem the person running the server can fix. The message says how."""


def wav_bytes(audio: np.ndarray, sample_rate: int) -> bytes:
    """16-bit mono WAV."""
    pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(sample_rate))
        out.writeframes(pcm.tobytes())
    return buffer.getvalue()


def find_ffmpeg(configured: str = "ffmpeg") -> str | None:
    return shutil.which(configured or "ffmpeg")


def write_audio(
    audio: np.ndarray, sample_rate: int, path: Path, fmt: str, ffmpeg: str = "ffmpeg", bitrate: int = DEFAULT_BITRATE
) -> None:
    """Write `audio` to `path` in the given format ("m4a", "mp3" or "wav"). `bitrate` is in kbit/s."""
    if fmt not in FORMATS:
        raise AudioError(f"Unknown audio format '{fmt}'. Use one of: {', '.join(FORMATS)}.")
    if isinstance(bitrate, bool) or not isinstance(bitrate, int) or not MIN_BITRATE <= bitrate <= MAX_BITRATE:
        raise AudioError(f"The bitrate must be a whole number from {MIN_BITRATE} to {MAX_BITRATE} (kbit/s). 64 is a good value.")
    data = wav_bytes(audio, sample_rate)
    path = Path(path)
    if fmt == "wav":
        path.write_bytes(data)
        return
    program = find_ffmpeg(ffmpeg)
    if not program:
        raise AudioError(
            f"ffmpeg was not found, and it is needed to make {fmt} files. Install it "
            '(macOS: brew install ffmpeg; Debian/Ubuntu: sudo apt install ffmpeg), or ask for "format": "wav".'
        )
    # An argument list, never a shell string. The WAV goes in on standard input.
    command = [program, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "wav", "-i", "pipe:0"]
    command += _ENCODER_ARGS[fmt] + ["-b:a", f"{bitrate}k", str(path)]
    try:
        done = subprocess.run(command, input=data, capture_output=True, timeout=600, check=False)
    except subprocess.TimeoutExpired:
        raise AudioError("ffmpeg took too long to encode the audio. Try a shorter text.") from None
    except OSError as error:
        raise AudioError(f"ffmpeg could not be started ({error.strerror or error}). Check the 'ffmpeg' setting.") from None
    if done.returncode != 0 or not path.exists() or path.stat().st_size == 0:
        path.unlink(missing_ok=True)
        detail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no message"]
        raise AudioError(f"ffmpeg could not make the {fmt} file ({detail[0][:200]}). Ask for \"format\": \"wav\" instead.")
