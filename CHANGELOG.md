# Changelog

All notable changes to this project are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Skill 0.1.5] - 2026-12-28

### Security
- Fixes from the skills.sh Snyk audit: the helper script no longer runs `rm -rf` on a bare variable. The cleanup of a
  half-downloaded app folder now refuses an empty path, a path with `..`, or anything outside the cache folder.

## [Skill 0.1.4] - 2026-12-09

### Fixed (agent skill `read-aloud`, fourth ClawHub security scan)
- The `page` command no longer resolves the timings file through symlinks: a symlinked file, or a file in a
  folder reached through a symlink, is refused, so the page is only ever written next to the real file.

## [Skill 0.1.3] - 2026-12-09

### Fixed (agent skill `read-aloud`, third ClawHub security scan)
- The hidden `--list-audio` option is removed: the helper writes no file outside the chosen output folder.
  `say` now prints one `AUDIO: <path>` line per audio file and the shell wrapper reads those for `--play`.
- The output folder is no longer resolved through symlinks: if the folder or any folder above it is a symlink,
  the helper refuses and names the real path to use instead.

## [Skill 0.1.2] - 2026-12-09

### Fixed (agent skill `read-aloud`, second ClawHub security scan)
- Every file the Python helper writes (audio, timings, page, and the internal audio list) is created with
  `O_CREAT|O_EXCL|O_NOFOLLOW`: an existing file is never truncated and a symlink is never followed. The
  internal `--list-audio` destination is refused before any work if anything is already there.
- The shell helper runs with `set -o noclobber`, removes its own state file before each write, refuses a state
  folder that is a symlink or not owned by the user (and keeps it at mode 700), and passes the audio list
  through a new private `mktemp -d` folder that is removed when the command ends (no fixed `last-audio.txt`).

### Added
- `SKILL.md` declares its tool scope (`permissions`): the local tools it runs, loopback-only network, new files
  only in the chosen output folder, the background server it starts and stops, and the variables it reads.

### Changed
- `SKILL.md` wording about `READ_ALONG_VOICE_TOKEN` (no behaviour change).

## [Skill 0.1.1] - 2026-12-09

### Fixed (agent skill `read-aloud`, from the ClawHub security scan)
- The helper never follows an HTTP redirect from the voice server (urllib and curl), only talks to a loopback
  address (`127.0.0.1`, `::1`, `localhost`), and sends `READ_ALONG_VOICE_TOKEN` only there.
- No overwrite for multipart output: every planned `.m4a`, `.json` and `.html` of every part is checked before a
  name is chosen, and each file is created exclusively; `page` refuses to replace an existing `.html`.
- `SKILL.md` header is valid YAML (the description is quoted) and carries `version: 0.1.1`; no `sudo` in the
  install hints; the example uses a `<file>` placeholder; how the background server is stopped is documented.

## [0.1.0] - unreleased

First version.

### Added
- Local HTTP server: `POST /speak` (text in; audio plus one start/end time per word out), `GET /voices`,
  `GET /health`, `GET /audio/<hash>.<format>`.
- Word timings that match the `<read-along>` component's word list one for one, for any text. The component's
  splitting rule is ported to Python and tested against the output of the real JavaScript function.
- Long text is cut at paragraphs and sentences, spoken in pieces and joined, with continuous timings.
- Command line: `read-along-voice serve`, `read-along-voice speak input.txt -o out/`, `read-along-voice voices`.
- `./run.sh`: one command that makes the environment, installs pinned packages and starts the server.
- Disk cache of finished speech with a size cap.
- `config.example.toml` with every setting explained.
- Safe defaults: listens on this computer only, local web pages only, optional API token that is required
  before the server will listen on a network address, request and text size limits.
- Demo page at `/demo/` using the `<read-along>` component.
- `samples/alice.m4a` and `samples/alice.json`: a ready-made speech sample with word timings.
- 28 English voices with model word times; 13 voices in five other languages with estimated word times.
- An agent skill (`openclaw-skill/`, copied to `SKILL.md` at the root) so an OpenClaw or Claude Code agent can
  read a text or Markdown file aloud on request: M4A, word timings and a self-contained page.
