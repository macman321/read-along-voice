"""The Kokoro speech engine.

Everything that touches PyTorch and the model is in this file and is imported
only when the first sentence is spoken, so the rest of the package (and its
tests) work without the model installed.
"""

from __future__ import annotations

import logging
import os
import threading

import numpy as np

from .align import Token
from .voices import LANGUAGES, is_known_voice

log = logging.getLogger("read_along_voice")

REPO_ID = "hexgrad/Kokoro-82M"
MODEL_FILE = "kokoro-v1_0.pth"
SAMPLE_RATE = 24000


class EngineError(RuntimeError):
    """A problem the person running the server can fix. The message says how."""


def token_times(
    tokens: list[tuple[str, bool]], durations: list[int], vocab
) -> list[tuple[float, float] | None]:
    """Start and end of each token, in seconds, from the model's predicted durations.

    ``tokens`` are (phonemes, has_space_after) pairs; ``durations`` has one
    entry per phoneme the model actually used, plus one at each end.

    This follows ``KPipeline.join_timestamps`` in the kokoro package
    (Apache-2.0), with one difference that matters for accuracy: the model
    silently drops phoneme characters that are not in its vocabulary, so
    they must not be counted here either. Counting them (as the original
    does) shifts every later word in the chunk.

    A duration step is 1/40 s. Counting is done in half steps (1/80 s) so
    the space between two words can be cut in the middle.
    """
    out: list[tuple[float, float] | None] = [None] * len(tokens)
    if not tokens or len(durations) < 3:
        return out
    last = len(durations) - 1  # index of the closing entry
    left = right = 2 * max(0, durations[0] - 3)
    i = 1
    for k, (phonemes, space) in enumerate(tokens):
        if i >= last:
            break
        count = sum(1 for p in phonemes if p in vocab)
        if count == 0:
            if space:
                left = right + durations[i]
                right = left + durations[i]
                i += 1
            continue
        j = i + count
        if j > last:
            break
        start = left
        token_dur = sum(durations[i:j])
        space_dur = durations[j] if space and j < last else 0
        left = right + 2 * token_dur + space_dur
        out[k] = (start / 80, left / 80)
        right = left + space_dur
        i = j + (1 if space and j < last else 0)
    return out


class KokoroEngine:
    sample_rate = SAMPLE_RATE

    def __init__(self, device: str = "cpu", allow_downloads: bool = True):
        # No usage reporting to Hugging Face. Set before its library is first imported.
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        self.device = device
        self.allow_downloads = allow_downloads
        self._lock = threading.Lock()
        self._model = None
        self._pipelines: dict[str, object] = {}
        self._voices: dict[str, object] = {}

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # -- files ------------------------------------------------------------

    def _file(self, filename: str) -> str:
        """Path of a model file: from the local cache, downloading only if allowed."""
        from huggingface_hub import hf_hub_download

        try:
            return hf_hub_download(repo_id=REPO_ID, filename=filename, local_files_only=True)
        except Exception:
            if not self.allow_downloads:
                raise EngineError(
                    f"The model file '{filename}' is not on this computer and downloads are turned off. "
                    "Set allow_downloads = true in config.toml and start the server again."
                ) from None
        log.info("Downloading %s from %s (first use only)", filename, REPO_ID)
        try:
            return hf_hub_download(repo_id=REPO_ID, filename=filename)
        except Exception as error:
            raise EngineError(
                f"Could not download '{filename}' from Hugging Face ({type(error).__name__}). "
                "Check your internet connection and try again."
            ) from None

    def installed_voices(self) -> set[str]:
        """Voices already downloaded. Never touches the network."""
        try:
            from huggingface_hub import scan_cache_dir

            for repo in scan_cache_dir().repos:
                if repo.repo_id == REPO_ID:
                    return {
                        f.file_name[:-3]
                        for rev in repo.revisions
                        for f in rev.files
                        if f.file_name.endswith(".pt") and f.file_path.parent.name == "voices"
                    }
        except Exception:
            pass
        return set()

    # -- loading ----------------------------------------------------------

    def _load_model(self):
        if self._model is None:
            try:
                import torch
                from kokoro import KModel
            except ImportError:
                raise EngineError(
                    "The Kokoro speech model is not installed. Start the server with ./run.sh, "
                    "or install it with: uv sync --extra kokoro"
                ) from None
            device = self.device
            if device == "auto":
                device = "cuda" if torch.cuda.is_available() else "cpu"
            if device == "mps":
                os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
            self._model = KModel(repo_id=REPO_ID, config=self._file("config.json"), model=self._file(MODEL_FILE))
            self._model = self._model.to(device).eval()
            log.info("Kokoro model loaded on %s", device)
        return self._model

    def _pipeline(self, lang: str):
        if lang not in self._pipelines:
            model = self._load_model()
            from kokoro import KPipeline

            self._pipelines[lang] = KPipeline(lang_code=lang, repo_id=REPO_ID, model=model)
        return self._pipelines[lang]

    def _voice(self, voice: str):
        if voice not in self._voices:
            import torch

            self._voices[voice] = torch.load(self._file(f"voices/{voice}.pt"), weights_only=True)
        return self._voices[voice]

    def warm_up(self, voice: str) -> None:
        """Load the model and one voice now instead of on the first request."""
        self.speak("Ready.", voice, 1.0)

    # -- speaking ---------------------------------------------------------

    def speak(self, text: str, voice: str, speed: float) -> tuple[np.ndarray, list[Token] | None]:
        if not is_known_voice(voice):
            raise EngineError(f"Unknown voice '{voice}'. Ask GET /voices for the list.")
        lang = voice[0]
        word_times = LANGUAGES[lang][2]
        with self._lock:
            pipeline = self._pipeline(lang)
            pack = self._voice(voice)
            # Hand the pipeline the loaded voice directly, so it never resolves
            # a voice name to a file or a download by itself.
            pipeline.voices[voice] = pack
            parts: list[np.ndarray] = []
            tokens: list[Token] = []
            samples = 0
            if word_times:
                # preprocess=False: the text is spoken as written. (By default
                # the model would treat "[text](/.../)" as pronunciation markup.)
                _, mtokens = pipeline.g2p(text, preprocess=False)
                results = pipeline.generate_from_tokens(mtokens, voice=voice, speed=speed)
            else:
                results = pipeline(text, voice=voice, speed=speed, split_pattern=None)
            vocab = getattr(self._model, "vocab", None) or {}
            for result in results:
                if result.audio is None:
                    continue
                audio = result.audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
                offset = samples / SAMPLE_RATE
                mtokens = list(result.tokens or [])
                if mtokens and result.pred_dur is not None:
                    times = token_times(
                        [(t.phonemes or "", bool(t.whitespace)) for t in mtokens],
                        [int(d) for d in result.pred_dur.detach().cpu().tolist()],
                        vocab,
                    )
                else:
                    times = [None] * len(mtokens)
                for t, time in zip(mtokens, times):
                    tokens.append(
                        Token(
                            t.text,
                            t.whitespace or "",
                            offset + time[0] if time else None,
                            offset + time[1] if time else None,
                        )
                    )
                parts.append(audio)
                samples += audio.size
        audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        return audio, (tokens if word_times and tokens else None)
