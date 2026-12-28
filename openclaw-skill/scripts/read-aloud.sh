#!/usr/bin/env bash
# Reads text aloud with the local read-along-voice server (127.0.0.1 only). Nothing leaves this computer.
#   read-aloud.sh start                     start the voice server (the first run installs and downloads)
#   read-aloud.sh status                    is it running, and where
#   read-aloud.sh stop                      stop the server, and anything this helper is playing
#   read-aloud.sh say <file|-> [options]    make <name>.m4a and <name>.json (starts the server if needed)
#        --voice ID  --speed N  --out DIR  --name NAME  --title TEXT  --page  --play
#        --markdown | --plain  --read-secrets
#   read-aloud.sh clean <file|->            print the text as it will be spoken; makes no audio
#   read-aloud.sh page <name.json>          write <name>.html for audio made earlier
#   read-aloud.sh voices                    list the voices
#   read-aloud.sh play <audio file>         play it now (macOS)
#   read-aloud.sh quiet                     stop what "play" started
set -euo pipefail
# ">" never replaces a file that is already there (each write below removes its own state file first).
set -o noclobber

# The commit of read-along-voice this skill uses. The project has no release tags yet:
# bump this to the release commit (or switch to a tag) on every release.
COMMIT="9ec6e5c82c5b11b77665ac2b4c74f72f673d49f4"
REPO="https://github.com/macman321/read-along-voice.git"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CACHE="${READ_ALOUD_HOME:-$HOME/.cache/read-aloud}"
RUN="$CACHE/run"
PIDFILE="$RUN/server.pid"
PORTFILE="$RUN/port"
LOG="$RUN/server.log"
PLAYPID="$RUN/play.pid"
WAIT="${READ_ALOUD_WAIT:-120}"   # seconds "start" waits before it says "still starting"
ME="read-aloud.sh"

say() { printf '%s\n' "$*"; }
fail() { printf '%s\n' "$*" >&2; exit 1; }

# Remove a half-downloaded "<app>.tmp" folder. Refuses anything that is not inside the cache folder.
remove_tmp() {
  local target="${1:-}.tmp"
  [ -n "${1:-}" ] && [ -n "${CACHE:-}" ] || fail "Refusing to remove: the app folder or the cache folder is empty."
  case "$target" in
    *..*) fail "Refusing to remove $target: the path contains '..'." ;;
    "$CACHE"/?*) ;;
    *) fail "Refusing to remove $target: it is not inside $CACHE." ;;
  esac
  rm -rf "$target"
}

# The helper's own state folder: a real folder owned by this user, private (700), never a symlink.
private_run() {
  [ ! -L "$RUN" ] || fail "$RUN is a symlink. Remove it and try again."
  mkdir -p "$RUN"
  [ -d "$RUN" ] && [ ! -L "$RUN" ] && [ -O "$RUN" ] || fail "$RUN is not a folder owned by you. Remove it and try again."
  chmod 700 "$RUN"
}

# Where read-along-voice is (or will be). Prints a path; downloads nothing.
app_dir() {
  # Installed from the project's own repository (scripts/ at its root, or openclaw-skill/scripts/
  # in a checkout): the server is right here.
  local root
  for root in "$HERE/.." "$HERE/../.."; do
    if [ -f "$root/run.sh" ] && [ -f "$root/pyproject.toml" ] && [ -f "$root/demo/read-along.js" ]; then
      (cd "$root" && pwd)
      return
    fi
  done
  say "$CACHE/app-${COMMIT:0:12}"
}

# True if the process in a PID file is alive and is one this helper started.
alive() {
  local file="$1" pattern="$2" pid
  [ -f "$file" ] || return 1
  pid="$(cat "$file" 2>/dev/null || true)"
  case "$pid" in '' | *[!0-9]*) return 1 ;; esac
  kill -0 "$pid" 2>/dev/null || return 1
  # After a restart of the computer the number may belong to some other program: leave that alone.
  local command
  command="$(ps -o command= -p "$pid" 2>/dev/null || true)"
  [[ "$command" =~ $pattern ]]
}

running() { alive "$PIDFILE" 'run\.sh|read-along-voice'; }
port() { cat "$PORTFILE" 2>/dev/null || true; }
healthy() {
  local p answer
  p="$(port)"
  [ -n "$p" ] || return 1
  answer="$(curl --silent --fail --max-time 3 --noproxy '*' --max-redirs 0 --proto '=http' "http://127.0.0.1:$p/health" 2>/dev/null)" || return 1
  [[ "$answer" == *'"status"'* ]]
}

# Every process below the one given (the server runs as a child of uv).
descendants() {
  local child
  for child in $(pgrep -P "$1" 2>/dev/null || true); do
    say "$child"
    descendants "$child"
  done
}

stop_tree() {
  local pid="$1" all one n
  all="$pid $(descendants "$pid" | tr '\n' ' ')"
  kill "$pid" 2>/dev/null || true
  for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.25
  done
  # Anything still there after five seconds (or left behind by its parent) is told again, then made to.
  for one in $all; do kill "$one" 2>/dev/null || true; done
  sleep 0.2
  for one in $all; do kill -KILL "$one" 2>/dev/null || true; done
}

quiet() {
  if alive "$PLAYPID" 'afplay'; then
    kill "$(cat "$PLAYPID")" 2>/dev/null || true
    say "Playback stopped."
  fi
  rm -f "$PLAYPID"
}

stop() {
  quiet
  if running; then
    stop_tree "$(cat "$PIDFILE")"
    say "Voice server stopped."
  else
    say "Voice server was not running."
  fi
  rm -f "$PIDFILE" "$PORTFILE"
}

status() {
  if running && healthy; then
    say "Voice server is running: http://127.0.0.1:$(port)"
  elif running; then
    say "Voice server is still starting (the first run installs packages and downloads the voice model)."
    say "Progress is in $LOG"
  else
    rm -f "$PIDFILE" "$PORTFILE"
    say "Voice server is not running."
  fi
}

need_tools() {
  command -v uv >/dev/null 2>&1 || fail "'uv' is needed (it fetches Python and the packages). Install it: brew install uv (macOS) or see https://docs.astral.sh/uv/ , then try again."
  command -v ffmpeg >/dev/null 2>&1 || fail "ffmpeg is needed to make M4A files. Install it: brew install ffmpeg (macOS) or your system's package manager (Debian/Ubuntu: the ffmpeg package; the user installs it), then try again."
  command -v curl >/dev/null 2>&1 || fail "curl is needed. Install curl and try again."
}

download() {
  local app="$1"
  [ -f "$app/run.sh" ] && return
  command -v git >/dev/null 2>&1 || fail "git is needed to download read-along-voice. Install git and try again."
  mkdir -p "$CACHE"
  remove_tmp "$app"
  say "Downloading read-along-voice ($COMMIT) into $app"
  {
    git init --quiet "$app.tmp" \
      && git -C "$app.tmp" fetch --quiet --depth 1 "$REPO" "$COMMIT" \
      && git -C "$app.tmp" -c advice.detachedHead=false checkout --quiet FETCH_HEAD
  } >&2 || { remove_tmp "$app"; fail "Could not download read-along-voice from $REPO. Check the internet connection and try again."; }
  mv "$app.tmp" "$app"
}

port_in_use() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

start() {
  need_tools
  if running; then
    if healthy; then
      say "Voice server is already running: http://127.0.0.1:$(port)"
      return 0
    fi
  else
    local app p=""
    app="$(app_dir)"
    download "$app"
    private_run
    rm -f "$PIDFILE" "$PORTFILE" "$LOG"
    # First free port from 8123 up: 8123 is often taken by another copy of the server.
    local candidate
    for candidate in 8123 8124 8125 8126 8127 8128 8129 8130 8131 8132 8133 8134 8135 8136 8137 8138 8139 8140 8141 8142 8143; do
      if ! port_in_use "$candidate"; then
        p="$candidate"
        break
      fi
    done
    [ -n "$p" ] || fail "No free port between 8123 and 8143. Stop another program using them and try again."
    if [ ! -d "$app/.venv" ]; then
      say "First run: installing the packages (about 1 GB, into $app/.venv) and, if it is not on this"
      say "computer yet, downloading the Kokoro voice model (about 330 MB) from Hugging Face. This takes a few minutes."
    fi
    # In the background so this command can return; it is not a service: nothing restarts it, it does not
    # survive a reboot, and "$ME stop" ends it (the PID is in $PIDFILE). It listens on 127.0.0.1 only.
    (
      cd "$app"
      nohup ./run.sh --host 127.0.0.1 --port "$p" >"$LOG" 2>&1 &
      echo $! >"$PIDFILE"
    )
    printf '%s' "$p" >"$PORTFILE"
  fi

  local waited=0
  while [ "$waited" -lt "$WAIT" ]; do
    if healthy; then
      say "Voice server is running: http://127.0.0.1:$(port)"
      say "It is only reachable from this computer. Stop it with: $ME stop"
      return 0
    fi
    if ! running; then
      rm -f "$PIDFILE" "$PORTFILE"
      say "The voice server did not start. The end of $LOG:" >&2
      tail -n 8 "$LOG" >&2 || true
      exit 1
    fi
    sleep 1
    waited=$((waited + 1))
  done
  say "Voice server is still starting (installing packages or downloading the voice model)."
  say "Check again in a minute with: $ME status     Progress is in $LOG"
  return 75
}

# A Python for the small text helper: the server's own, or any Python 3.9+ on this computer.
python_bin() {
  local app="$1"
  if [ -x "$app/.venv/bin/python" ]; then
    say "$app/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    command -v python3
  else
    fail "No Python found yet. Run '$ME start' once (it installs one), then try again."
  fi
}

ensure_running() {
  if ! { running && healthy; }; then
    start >&2 || fail "The voice server is not ready yet. Run '$ME status' until it says running, then try again."
  fi
}

play() {
  local file="$1"
  [ -f "$file" ] || fail "File not found: $file"
  command -v afplay >/dev/null 2>&1 || fail "Playing from this helper needs macOS (afplay). The audio is at $file: open it with any player."
  private_run
  quiet >/dev/null
  # READ_ALOUD_VOLUME: 0 (silent) to 1 (normal). Unset means normal.
  local volume="${READ_ALOUD_VOLUME:-1}"
  printf '%s' "$volume" | grep -Eq '^(0(\.[0-9]+)?|1(\.0+)?)$' || fail "READ_ALOUD_VOLUME must be a number from 0 to 1."
  # In the background so the agent is not blocked while it plays; "$ME quiet" or "$ME stop" ends it.
  nohup afplay -v "$volume" "$file" >/dev/null 2>&1 &
  echo $! >"$PLAYPID"
  say "Playing $file    Stop it with: $ME quiet"
}

say_command() {
  [ $# -ge 1 ] || fail "Usage: $ME say <file|-> [--voice ID] [--speed N] [--out DIR] [--name NAME] [--title TEXT] [--page] [--play] [--markdown|--plain] [--read-secrets]"
  local want_play=0 arg
  local -a args=()
  for arg in "$@"; do
    case "$arg" in
      --play) want_play=1 ;;
      --server | --server=* | --component | --component=*) fail "$arg is set by the helper and cannot be given." ;;
      *) args+=("$arg") ;;
    esac
  done
  [ "${#args[@]}" -ge 1 ] || fail "Say what to read: $ME say <file|-> [options]"
  need_tools
  local app py
  app="$(app_dir)"
  ensure_running
  py="$(python_bin "$app")"
  private_run
  # The Python helper prints one "AUDIO: <path>" line per audio file it made; the first one is played with --play.
  local out first count
  out="$("$py" "$HERE/read_aloud.py" say "${args[@]}" --server "http://127.0.0.1:$(port)" --component "$app/demo/read-along.js")" || { rc=$?; printf '%s\n' "$out"; exit "$rc"; }
  printf '%s\n' "$out" | grep -v '^AUDIO: ' || true
  first="$(printf '%s\n' "$out" | sed -n 's/^AUDIO: //p' | head -n 1)"
  count="$(printf '%s\n' "$out" | grep -c '^AUDIO: ' || true)"
  if [ "$want_play" = 1 ] && [ -n "$first" ]; then
    play "$first"
    [ "$count" -le 1 ] || say "Only the first part is playing. Play the next ones with: $ME play <file>"
  fi
}

case "${1:-}" in
  start) start ;;
  status) status ;;
  stop) stop ;;
  say) shift; say_command "$@" ;;
  clean)
    [ $# -ge 2 ] || fail "Usage: $ME clean <file|-> [--markdown|--plain]"
    shift
    "$(python_bin "$(app_dir)")" "$HERE/read_aloud.py" clean "$@" ;;
  page)
    [ $# -ge 2 ] || fail "Usage: $ME page <name.json> [--title TEXT]"
    shift
    app="$(app_dir)"
    [ -f "$app/demo/read-along.js" ] || fail "read-along-voice is not downloaded yet. Run '$ME start' once, then try again."
    "$(python_bin "$app")" "$HERE/read_aloud.py" page "$@" --component "$app/demo/read-along.js" ;;
  voices)
    need_tools
    ensure_running
    "$(python_bin "$(app_dir)")" "$HERE/read_aloud.py" voices --server "http://127.0.0.1:$(port)" ;;
  play)
    [ $# -eq 2 ] || fail "Usage: $ME play <audio file>"
    play "$2" ;;
  quiet) quiet ;;
  *) fail "Usage: $ME start | status | stop | say <file|-> [options] | clean <file|-> | page <name.json> | voices | play <audio file> | quiet" ;;
esac
