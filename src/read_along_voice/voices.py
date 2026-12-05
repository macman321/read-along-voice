"""The voices this server offers.

These are the voice names published with Kokoro-82M v1.0. The first letter is
the language, the second is f (female) or m (male). Word times from the model
exist for English only; for the other languages the server estimates them.
Japanese and Chinese voices are left out: they need extra packages, and the
<read-along> component cannot split text without spaces into words.
"""

from __future__ import annotations

import re

LANGUAGES = {
    "a": ("en-US", "American English", True),
    "b": ("en-GB", "British English", True),
    "e": ("es", "Spanish", False),
    "f": ("fr-FR", "French", False),
    "h": ("hi", "Hindi", False),
    "i": ("it", "Italian", False),
    "p": ("pt-BR", "Brazilian Portuguese", False),
}

VOICE_IDS = [
    "af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica", "af_kore", "af_nicole", "af_nova", "af_river",
    "af_sarah", "af_sky", "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam", "am_michael", "am_onyx",
    "am_puck", "am_santa",
    "bf_alice", "bf_emma", "bf_isabella", "bf_lily", "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
    "ef_dora", "em_alex", "em_santa",
    "ff_siwis",
    "hf_alpha", "hf_beta", "hm_omega", "hm_psi",
    "if_sara", "im_nicola",
    "pf_dora", "pm_alex", "pm_santa",
]  # fmt: skip

_VOICE_RE = re.compile(r"^[a-z]{2}_[a-z]{2,16}$")


def is_known_voice(voice: object) -> bool:
    """True only for a name on the list above. Anything else (paths, blends) is refused."""
    return isinstance(voice, str) and bool(_VOICE_RE.match(voice)) and voice in VOICE_IDS


def describe(voice: str) -> dict:
    lang, language, word_times = LANGUAGES[voice[0]]
    return {
        "id": voice,
        "name": voice.split("_", 1)[1].capitalize(),
        "lang": lang,
        "language": language,
        "gender": "female" if voice[1] == "f" else "male",
        "timings": "model" if word_times else "estimated",
    }


def all_voices() -> list[dict]:
    return [describe(v) for v in VOICE_IDS]
