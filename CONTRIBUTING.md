# Contributing

Thanks for wanting to help. This is a small project; small, focused changes are the easiest to review.

## Set up

You need [uv](https://docs.astral.sh/uv/) and, for M4A/MP3 output, ffmpeg.

```sh
git clone https://github.com/macman321/read-along-voice
cd read-along-voice
uv sync --extra dev                 # the server and test tools, no speech model (fast)
uv run --extra dev pytest           # about 1,100 tests in half a minute
```

To work with real speech, add the model (about 1 GB of packages, plus a 330 MB model download on first use):

```sh
uv sync --extra dev --extra kokoro
uv run --extra dev --extra kokoro pytest -m slow     # really loads Kokoro and speaks
./run.sh                                             # start the server
```

## The one rule that matters

The server must return exactly one timing per word **as the `<read-along>` component counts words**. That rule
lives in three places that have to agree:

1. the component's `tokenize()` (in the read-along project, `src/core.js`);
2. our port of it, `src/read_along_voice/words.py`;
3. `tests/fixtures/words.json`, which is the output of (1) and is what (2) is tested against.

If the component's rule changes, or you want to add a tricky string:

```sh
# with the read-along project checked out next to this one
node scripts/make_fixtures.mjs            # or: node scripts/make_fixtures.mjs /path/to/read-along/src/core.js
uv run --extra dev pytest tests/test_words.py tests/test_align.py
```

Add new tricky strings to the `cases` list in `scripts/make_fixtures.mjs`, not to the JSON by hand.

## Where things are

| File | What it does |
| --- | --- |
| `src/read_along_voice/words.py` | The component's word and sentence splitting, in Python |
| `src/read_along_voice/align.py` | Maps model tokens onto words; fills in missing times; enforces the guarantees |
| `src/read_along_voice/synth.py` | Cuts text into chunks, joins the audio, keeps times continuous |
| `src/read_along_voice/engine.py` | The only file that touches Kokoro and PyTorch |
| `src/read_along_voice/server.py` | The HTTP API and its security checks |
| `src/read_along_voice/config.py` | Settings and their error messages |
| `src/read_along_voice/cache.py`, `audio.py`, `voices.py`, `cli.py` | Cache, audio files, voice list, command line |
| `demo/` | The demo page (plain HTML and JavaScript, no build step) |
| `scripts/measure.py` | Measures speed and timing accuracy; the README numbers come from it |
| `scripts/check_demo.mjs` | Drives the demo in a headless browser and retakes the screenshots in `docs/` |
| `openclaw-skill/` | The agent skill: `SKILL.md`, `scripts/read-aloud.sh` (server start/stop, playback) and `scripts/read_aloud.py` (text tidying, secrets check, the page). Edit these, then run `python scripts/sync_skill.py` to refresh the copies at the repository root; a test fails if they differ |
| `scripts/check_read_aloud_page.mjs` | Opens a page written by the skill in a headless browser and checks playback and highlighting |

## Before you open a pull request

- `uv run --extra dev pytest` passes. If you touched `engine.py`, `synth.py` or `align.py`, also run
  `pytest -m slow`.
- New behaviour has a test. Tests for the API use the stand-in engine in `tests/conftest.py`, so they need no model.
- Error messages say what to do next, in plain words ("Start it with ./run.sh"), not just what went wrong.
- Nothing logs or stores the text people send, beyond the cache described in `SECURITY.md`.
- If you changed the demo page: no browser-default controls or dialogs (`alert`, `confirm`, `prompt`, native
  `<select>`, `<audio controls>`), touch targets at least 44 px, works in light and dark, respects
  "reduce motion". Run `node scripts/check_demo.mjs http://127.0.0.1:<port>` against a running server (it needs
  Playwright; see the top of that file).
- Update `CHANGELOG.md`, and `README.md` if behaviour or settings changed.

## Reporting a timing problem

Please include the exact text, the voice and speed, and which word the highlight was wrong on. If the count is
wrong (the component says "The audio has timings for N words but the text has M"), that is a bug in this project
by definition: the text alone is enough to reproduce it.

Security problems: see `SECURITY.md`.
