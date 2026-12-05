"""Makes samples/alice.m4a and samples/alice.json: real speech with word timings.

    uv run --extra kokoro python scripts/make_sample.py

The text is the opening of "Alice's Adventures in Wonderland" (Lewis Carroll, 1865, public
domain; Project Gutenberg eBook #11), the same paragraphs the <read-along> demo uses. The
JSON has the layout that demo reads: { text, src, words: [{ start, end }] }.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from read_along_voice.audio import write_audio  # noqa: E402
from read_along_voice.cli import _quiet_libraries  # noqa: E402
from read_along_voice.engine import KokoroEngine  # noqa: E402
from read_along_voice.synth import synthesize  # noqa: E402

VOICE = "af_heart"
BITRATE = 40  # kbit/s: keeps the file small enough to ship in a repository

text = (ROOT / "tests" / "texts" / "alice.txt").read_text(encoding="utf-8").strip()
_quiet_libraries()
speech = synthesize(text, VOICE, 1.0, KokoroEngine())
out = ROOT / "samples"
out.mkdir(exist_ok=True)
write_audio(speech.audio, speech.sample_rate, out / "alice.m4a", "m4a", bitrate=BITRATE)
(out / "alice.json").write_text(
    json.dumps(
        {
            "note": "Real speech with word timings, made by read-along-voice (scripts/make_sample.py) "
            f"with the Kokoro-82M voice {VOICE}. Text: Alice's Adventures in Wonderland, chapter 1 (public domain).",
            "text": text,
            "src": "alice.m4a",
            "duration": speech.duration,
            "voice": VOICE,
            "timings": speech.timings,
            "words": [{"start": w["start"], "end": w["end"]} for w in speech.words],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    + "\n",
    encoding="utf-8",
)
size = sum(p.stat().st_size for p in out.iterdir() if p.name.startswith("alice."))
print(f"{len(speech.words)} words, {speech.duration:.1f} s, {size / 1024:.0f} kB in {out}")
