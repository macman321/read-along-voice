"""Measure speed and timing accuracy on this machine. The README's numbers come from this script.

    uv run --extra kokoro python scripts/measure.py tests/texts/*.txt [--whisper] [--voice af_heart]

For each text it reports:
  * the word count, and whether it equals the count from the real component (needs node
    and the <read-along> project checked out next to this one);
  * how long speaking took, and how many seconds of audio per second of work;
  * an onset check: for words that follow a pause, where the sound really starts in the
    audio compared with the reported start time;
  * with --whisper (needs the `whisper` command from openai-whisper): the difference
    between our word starts and the starts a speech recogniser hears in the audio.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from read_along_voice.audio import write_audio  # noqa: E402
from read_along_voice.cli import _quiet_libraries  # noqa: E402
from read_along_voice.engine import KokoroEngine  # noqa: E402
from read_along_voice.synth import synthesize  # noqa: E402
from read_along_voice.words import tokenize  # noqa: E402


def js_words(path: Path) -> list[str] | None:
    core = ROOT.parent / "read-along" / "src" / "core.js"
    if not shutil.which("node") or not core.is_file():
        return None
    out = subprocess.run(["node", str(ROOT / "scripts" / "js_words.mjs"), str(path), str(core)], capture_output=True, check=True)
    return json.loads(out.stdout)


def onset_errors(speech) -> list[float]:
    """For words that start after at least 150 ms of pause: real sound onset minus reported start (seconds)."""
    sr = speech.sample_rate
    hop = sr // 200  # 5 ms
    frames = len(speech.audio) // hop
    rms = np.sqrt(np.mean(speech.audio[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    threshold = max(float(rms.max()) * 0.04, 1e-4)
    errors = []
    words = speech.words
    for k, w in enumerate(words):
        previous_end = words[k - 1]["end"] if k else 0.0
        if w["start"] - previous_end < 0.15 and k:
            continue
        centre = int(w["start"] * sr / hop)
        lo, hi = max(0, centre - 60), min(frames, centre + 60)  # look 300 ms either side
        # onsets: loud frames that come right after at least 40 ms of quiet; take the one nearest the reported start
        quiet_run, onsets = 0, []
        for f in range(lo, hi):
            if rms[f] < threshold:
                quiet_run += 1
            else:
                if quiet_run >= 8:
                    onsets.append(f)
                quiet_run = 0
        if onsets:
            onset = min(onsets, key=lambda f: abs(f - centre))
            errors.append(onset * hop / sr - w["start"])
    return errors


def normal(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def whisper_errors(speech, model: str) -> tuple[list[float], int]:
    """Our word starts minus the recogniser's, for words both agree on."""
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "speech.wav"
        write_audio(speech.audio, speech.sample_rate, wav, "wav")
        subprocess.run(
            ["whisper", str(wav), "--model", model, "--language", "en", "--word_timestamps", "True",
             "--output_format", "json", "--output_dir", folder, "--verbose", "False", "--fp16", "False"],
            check=True, capture_output=True,
        )  # fmt: skip
        heard = json.loads((Path(folder) / "speech.json").read_text(encoding="utf-8"))
    theirs = [(normal(w["word"]), w["start"]) for seg in heard["segments"] for w in seg.get("words", [])]
    theirs = [t for t in theirs if t[0]]
    ours = [(normal(w["text"]), w["start"]) for w in speech.words]
    matcher = difflib.SequenceMatcher(None, [o[0] for o in ours], [t[0] for t in theirs], autojunk=False)
    errors = []
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            errors.append(ours[a + k][1] - theirs[b + k][1])
    return errors, len(theirs)


def summary(errors: list[float]) -> str:
    if not errors:
        return "no data"
    absolute = sorted(abs(e) for e in errors)
    pick = lambda q: absolute[min(len(absolute) - 1, int(q * len(absolute)))]  # noqa: E731
    within = lambda limit: 100 * sum(1 for e in absolute if e <= limit) / len(absolute)  # noqa: E731
    return (
        f"n={len(errors)}  mean {1000 * statistics.mean(errors):+.0f} ms  median |err| {1000 * pick(0.5):.0f} ms  "
        f"90% within {1000 * pick(0.9):.0f} ms  max {1000 * absolute[-1]:.0f} ms  "
        f"within 100 ms: {within(0.1):.0f}%  within 200 ms: {within(0.2):.0f}%"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--voice", default="af_heart")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--whisper", action="store_true", help="also compare with the `whisper` speech recogniser")
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    _quiet_libraries()
    engine = KokoroEngine(device=args.device)
    started = time.monotonic()
    engine.warm_up(args.voice)
    print(f"model load + first sentence: {time.monotonic() - started:.1f} s (device {args.device})")

    for name in args.files:
        path = Path(name)
        text = path.read_text(encoding="utf-8")
        started = time.monotonic()
        speech = synthesize(text, args.voice, args.speed, engine)
        took = time.monotonic() - started
        with tempfile.TemporaryDirectory() as folder:
            t = time.monotonic()
            m4a = Path(folder) / "a.m4a"
            write_audio(speech.audio, speech.sample_rate, m4a, "m4a")
            encode, size = time.monotonic() - t, m4a.stat().st_size
        print(f"\n== {path.name}: {len(text)} characters, voice {args.voice}, speed {args.speed}")
        ours = [w["text"] for w in speech.words]
        component = js_words(path)
        if component is None:
            print(f"   words: {len(ours)} (python splitter {len(tokenize(text))}; component not checked: node or ../read-along missing)")
        else:
            print(f"   words: {len(ours)}; component (JavaScript) finds {len(component)}; identical list: {ours == component}")
        print(
            f"   audio {speech.duration:.1f} s in {took:.2f} s = {speech.duration / took:.0f}x real time; "
            f"{speech.chunks} chunks; m4a {size / 1024:.0f} kB encoded in {encode:.2f} s"
        )
        print(f"   timings: {speech.timings}; words with estimated time: {speech.estimated_words}")
        starts = [w["start"] for w in speech.words]
        ok = starts == sorted(starts) and all(0 <= w["start"] <= w["end"] <= speech.duration for w in speech.words)
        print(f"   in order, non-negative, inside the audio: {ok}")
        print(f"   onset check (words after a pause; sound onset minus reported start): {summary(onset_errors(speech))}")
        if args.whisper:
            if not shutil.which("whisper"):
                print("   whisper: command not found, skipped")
            else:
                t = time.monotonic()
                errors, heard = whisper_errors(speech, args.whisper_model)
                print(f"   whisper {args.whisper_model} heard {heard} words, {len(errors)} matched ours ({time.monotonic() - t:.0f} s)")
                print(f"   our start minus whisper's start: {summary(errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
