#!/bin/sh
# Start the read-along-voice server.
#
# The first run makes a private Python environment in .venv, installs the
# exact package versions listed in uv.lock, and (if the model is not on this
# computer yet) downloads Kokoro-82M from Hugging Face. Later runs start in
# a few seconds. Nothing is installed outside this folder.
#
#   ./run.sh                 start on http://127.0.0.1:8123
#   ./run.sh --port 8200     use another port
#   ./run.sh --help          all options
set -eu
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
  echo "This script needs 'uv', a small Python package manager." >&2
  echo "Install it from https://docs.astral.sh/uv/ (macOS: brew install uv), then run ./run.sh again." >&2
  exit 1
fi
if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Note: ffmpeg was not found. Only WAV audio will work until you install it (macOS: brew install ffmpeg)." >&2
fi

exec uv run --frozen --extra kokoro read-along-voice serve "$@"
