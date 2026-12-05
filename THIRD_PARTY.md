# Third-party software and models

read-along-voice itself is MIT licensed (see `LICENSE`). It builds on the work below. Nothing in this list is
written by, endorsed by, or affiliated with the read-along-voice contributors, and this project is not
affiliated with or endorsed by the authors of Kokoro.

## The speech model (downloaded, not bundled)

| What | Licence | Where it comes from |
| --- | --- | --- |
| **Kokoro-82M** model weights and voices, by hexgrad | Apache-2.0 | <https://huggingface.co/hexgrad/Kokoro-82M> |

The model weights (about 330 MB) and voice files (about 0.5 MB each) are **not in this repository**. The
server downloads them from Hugging Face the first time they are needed and keeps them in the Hugging Face
cache folder on your computer. Read the model card for its training data and intended use.

`samples/alice.m4a` is audio generated with Kokoro-82M (voice `af_heart`) from a public-domain text.

## Bundled in this repository

| What | Licence | Notes |
| --- | --- | --- |
| **read-along** web component (`demo/read-along.js`) | MIT, (c) 2026 read-along contributors | Unchanged copy of `dist/read-along.js` v0.1.0 from <https://github.com/macman321/read-along>. Licence text: `demo/read-along.LICENSE.txt`. |

Two pieces of this project's own code follow the logic of other projects and are marked in the source:

- `src/read_along_voice/words.py` is a port of `tokenize()` and `splitSentences()` from the read-along component (MIT).
- `token_times()` in `src/read_along_voice/engine.py` follows `KPipeline.join_timestamps` from the `kokoro`
  package (Apache-2.0), changed so that phoneme characters the model does not know are not counted.

## Installed as dependencies (not bundled)

Installed into `.venv` by `./run.sh`; exact versions are pinned in `uv.lock`. Licences are as declared by
each project; check the project itself if it matters to you.

Always installed:

| Package | Licence | Used for |
| --- | --- | --- |
| FastAPI | MIT | The HTTP API |
| Starlette | BSD-3-Clause | Web toolkit under FastAPI |
| Uvicorn | BSD-3-Clause | The web server |
| Pydantic | MIT | Required by FastAPI |
| NumPy | BSD-3-Clause | Audio arrays |

Installed with the speech model (`--extra kokoro`):

| Package | Licence | Used for |
| --- | --- | --- |
| kokoro | Apache-2.0 | Runs the Kokoro model |
| misaki | Apache-2.0 | Turns English text into phonemes |
| PyTorch (`torch`) | BSD-3-Clause, with parts under Apache-2.0, MIT and others | Runs the neural network |
| transformers, huggingface-hub | Apache-2.0 | Model building blocks; downloading the model |
| spaCy and `en_core_web_sm` | MIT | Splits English text for misaki |
| phonemizer-fork | GPL-3.0-or-later | Fallback pronunciation of unknown words (used by misaki) |
| espeakng-loader, which ships eSpeak NG | The package declares no licence; eSpeak NG itself is GPL-3.0-or-later | Fallback pronunciation of unknown words; phonemes for non-English voices |
| num2words | LGPL | Says numbers as words |
| loguru | MIT | Logging inside kokoro |

Note the GPL-licensed parts (phonemizer-fork and eSpeak NG). This project does not include or modify them; they are separate
programs that `misaki` installs and calls. If you redistribute a bundle that contains them (for example a
Docker image or an app), the GPL's terms apply to those parts of your bundle.

Test tools (`--extra dev`): pytest (MIT), httpx (BSD-3-Clause).

Not a Python package: **ffmpeg** (LGPL/GPL depending on the build) is called as a separate program to make
M4A and MP3 files. You install it yourself.

## Text

The sample text is from *Alice's Adventures in Wonderland* by Lewis Carroll (1865), in the public domain; text
from Project Gutenberg, eBook #11. `tests/texts/long.txt` and `tests/texts/tricky.txt` were written for this
project and are under its MIT licence.
