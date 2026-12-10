---
name: read-aloud
description: "Read text or an article aloud in a natural voice made on this computer: an M4A file, word timings, and a page that highlights each word."
version: 0.1.4
homepage: https://github.com/macman321/read-along-voice
metadata: {"openclaw": {"emoji": "🔊", "homepage": "https://github.com/macman321/read-along-voice", "os": ["darwin", "linux"], "requires": {"bins": ["uv", "ffmpeg", "curl"]}}}
permissions: ["shell: runs only {baseDir}/scripts/read-aloud.sh, which calls the local uv, ffmpeg, curl and python3 (and afplay on macOS for --play)", "network: only http://127.0.0.1 or ::1 (the voice server on this computer); no redirects, no proxy. The first start alone downloads the packages, the voice model and, when not installed from the repository, the project at one fixed commit", "files: reads the text file it is given; writes only new files in the chosen output folder (default ~/Downloads/read-aloud), never overwriting or following a symlink (the output folder and the folders above it must be real folders, not symlinks); writes no other file; keeps its state in ~/.cache/read-aloud", "processes: starts one local voice server in the background on 127.0.0.1 and stops it with read-aloud.sh stop; no service, cron or login item", "environment: reads READ_ALONG_VOICE_TOKEN (sent only to the local server), READ_ALOUD_HOME, READ_ALOUD_WAIT, READ_ALOUD_VOLUME"]
---

# Read text aloud, on this computer

Use this when the user says "read this to me", "read this aloud", "turn this article into audio", "make an
audio version of this file", or asks for a page that highlights the words as they are spoken.

It uses [read-along-voice](https://github.com/macman321/read-along-voice): a small server on this computer
(`127.0.0.1` only; the helper refuses any other address and never follows a redirect) that speaks with the open Kokoro voice model and reports the start and end time of every
word. The text never leaves the machine.

## What it needs (tell the user before the first run)

- `uv` (macOS: `brew install uv`), `ffmpeg` (macOS: `brew install ffmpeg`; Linux: the `ffmpeg` package from the
  system package manager) and `curl`. If one is missing, tell the user the install command and let them run it;
  do not install system packages yourself or ask for administrator rights.
- About 1.5 GB of free memory while the server runs.
- The first start installs the packages (about 1 GB, into the project's own `.venv` folder) and, if it is not on
  the computer yet, downloads the voice model (about 330 MB) from Hugging Face. That takes a few minutes and
  needs the internet once. After that it starts in seconds and works offline.
- When the skill was not installed from the project's repository, the first start also downloads the project
  from GitHub at one fixed commit into `~/.cache/read-aloud`.

## Read something

```bash
{baseDir}/scripts/read-aloud.sh say <file> [options]
```

`<file>` is a text or Markdown file, or `-` to read the text from standard input. If the user pasted text into
the chat, send it through standard input (a quoted here-document: `say - <<'EOF'`); do not put it on the command
line. The server is started first if it is not running.

| Option | Meaning |
| --- | --- |
| `--out DIR` | Folder to write into. Default `~/Downloads/read-aloud/`. Use the folder the user names. |
| `--name NAME` | File name without extension. Default: the input file's name. Nothing is overwritten: if any file the run would write (every part's `.m4a`, `.json`, `.html`) exists, the name gets `-2`, `-3`, and each file is created only if it does not exist yet. |
| `--voice ID` | A voice from the list below. Default `af_heart`. |
| `--speed N` | 0.5 to 2.0. Default 1. |
| `--page` | Also write `<name>.html`: one page that plays the audio and highlights each word. |
| `--title TEXT` | Title shown on the page. Default: the first heading, or the file name. |
| `--play` | macOS: start playing as soon as the audio is made. |
| `--markdown` / `--plain` | How to treat the text. Default: Markdown for `.md` files and standard input, plain for anything else. |

It prints what it made:

```
58 words, 26 s of audio, voice af_heart, speed 1.0
  ~/Downloads/read-aloud/note.m4a  (177 KB)
  ~/Downloads/read-aloud/note.json  (4 KB)
  ~/Downloads/read-aloud/note.html  (64 KB)
Changed for listening: 1 code example left out, 1 table left out, 1 web address shortened to the site name.
```

Tell the user the paths, the length, the voice, and what was left out. `<name>.json` holds the spoken text and
one `{ text, start, end }` per word, in seconds. About four seconds of work per minute of speech on a recent
Mac; a text over 20,000 characters is written as several parts (`<name>-1`, `<name>-2`, ...).

### What is done to the text first

Markdown is turned into something worth listening to: headings become sentences, links keep their words and
lose the address, a bare web address shrinks to the site name, bold and italic marks and HTML tags are dropped,
list items end with a full stop, each code block is replaced by the spoken words "Code example omitted.", and
each table by "Table omitted." Plain text is only tidied (wrapped lines joined, web addresses shortened).

To see exactly what will be spoken, without making audio:

```bash
{baseDir}/scripts/read-aloud.sh clean <file>
```

If the user wants a code block or a table read anyway, put it into the text as ordinary sentences yourself.

### Voices

`{baseDir}/scripts/read-aloud.sh voices` lists all 41. The first letter of an id is the language, the second is
`f` (female) or `m` (male).

| Language | Examples | Word timings |
| --- | --- | --- |
| American English | `af_heart` (default), `af_bella`, `af_nova`, `am_adam`, `am_michael` | exact (from the voice model) |
| British English | `bf_emma`, `bf_alice`, `bm_george`, `bm_daniel` | exact |
| Spanish, French, Hindi, Italian, Brazilian Portuguese | `ef_dora`, `ff_siwis`, `hf_alpha`, `if_sara`, `pf_dora` | **estimated** |

Only English has exact word timings. For the other languages the audio is real but the highlight can wander by
a word or two inside long sentences; the output says `timings: estimated`. Tell the user when that applies. No
Japanese or Chinese. Pick a voice in the language of the text.

### Listen now, or as a page

- `--play` (or `{baseDir}/scripts/read-aloud.sh play <file.m4a>`) plays through the Mac's speakers with
  `afplay`, in the background. `{baseDir}/scripts/read-aloud.sh quiet` stops it. Use it when the user asked to
  hear it now and you are running on the computer they are sitting at; otherwise give them the file.
- `--page` writes `<name>.html` next to the audio. The page carries the `<read-along>` component and the word
  timings inside it, and plays the `.m4a` beside it: tap a word to start there, and it has play, pause, sentence
  skip and speed. Keep the `.html` and `.m4a` together. It makes no network requests. Open it for the user only
  when they ask (`open <name>.html` on macOS, `xdg-open <name>.html` on Linux); otherwise give the path.
- A page for audio made earlier: `{baseDir}/scripts/read-aloud.sh page <name>.json`. It refuses if `<name>.html`
  already exists.

## The server

```bash
{baseDir}/scripts/read-aloud.sh start     # start it and wait until it answers
{baseDir}/scripts/read-aloud.sh status    # running, still starting, or not running
{baseDir}/scripts/read-aloud.sh stop      # stop it (and any playback this helper started)
```

- It listens on `127.0.0.1` only, on the first free port from 8123 (8123 is often taken); `start` and `status`
  print the address.
- On a first run `start` may say "still starting" after two minutes and exit with code 75 while packages and
  the model download. Run `status` every minute or so until it says running; tell the user it is downloading.
- If it says the server did not start, it shows the end of the log, which names the fix.
- `start` runs the server in the background (`nohup`) so the command can return. It is not a service: nothing
  restarts it, it does not survive a reboot, and nothing is added to cron, launchd, systemd or login items. Its
  process id is in `~/.cache/read-aloud/run/server.pid`; `stop` ends it and everything it started.
- `stop` only stops what this helper started. Stop the server when the user is done: it holds about 1.5 GB of
  memory while it runs.
- If the server was set up to require `READ_ALONG_VOICE_TOKEN`, the helper sends that value only to the
  loopback address it checked, and refuses redirects, so it cannot be passed to another host.

## Rules

- **Everything stays on this computer.** Never send the text, the audio or the timings to an online
  text-to-speech service or any other online service, and do not fall back to one if this fails. Keep the server
  on `127.0.0.1`: no other address, no tunnel, no public link.
- **Never read secrets aloud.** If the text looks like it contains passwords, API keys, tokens or private keys,
  the helper refuses (exit code 3) and says what kind of thing it saw and on which line. Tell the user that and
  ask. Only if they say to read it anyway, run again with `--read-secrets`. If you can see for yourself that a
  text holds secrets, ask before reading it even if the helper did not notice.
- Read only what the user asked for. Do not fetch web pages with this skill; if the user wants an article from
  the web read, get its text with your own tools first, save it as Markdown, and read that.
- `--play` makes sound on the computer's speakers. Do not use it unless the user asked to hear it now.
- Write only into the folder the user chose, or `~/Downloads/read-aloud/`.
- Do not edit the server's files. Problems go to https://github.com/macman321/read-along-voice/issues.

## Example

The user says: "Read my tea notes to me and make the page too." and names the Markdown file. Put that path in
place of `<file>`:

```bash
{baseDir}/scripts/read-aloud.sh say <file> --page --play
```

Then tell them: it is playing now (and `quiet` stops it), where the `.m4a`, `.json` and `.html` are, how long it
is, which voice, and that one code example and one table were left out. Later, when they are done:

```bash
{baseDir}/scripts/read-aloud.sh stop
```
