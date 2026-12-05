// src/core.js
var SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];
var MAX_CHUNK_CHARS = 220;
var MS_PER_UNIT = 54;
var WORDS_PER_MINUTE = 175;
var HAS_WORD_CHAR = /[\p{L}\p{N}]/u;
var WORD_CHARS = /[\p{L}\p{N}]/gu;
var TOKEN = /[^\s—]+—*|—+/gu;
var LEADING_PUNCT = /^["'“‘«(\[]+/u;
var SENTENCE_END = /[.!?…]+["'”’»)\]]*—*$/u;
var CLAUSE_END = /[,;:—–)]["'”’]*$/u;
var ABBREVIATIONS = /* @__PURE__ */ new Set([
  "mr",
  "mrs",
  "ms",
  "dr",
  "prof",
  "sr",
  "jr",
  "st",
  "vs",
  "mt",
  "messrs",
  "gen",
  "col",
  "capt",
  "lt",
  "sgt",
  "rev",
  "hon",
  "e.g",
  "i.e",
  "cf",
  "vol",
  "fig",
  "approx"
]);
function tokenize(text) {
  const out = [];
  const source = String(text ?? "");
  TOKEN.lastIndex = 0;
  let m;
  while (m = TOKEN.exec(source)) {
    if (HAS_WORD_CHAR.test(m[0])) out.push({ text: m[0], start: m.index, end: m.index + m[0].length });
  }
  return out;
}
function isAbbreviation(token, nextToken) {
  const core = token.replace(LEADING_PUNCT, "");
  if (!/\.$/.test(core)) return false;
  const bare = core.replace(/\.+$/, "").toLowerCase();
  if (ABBREVIATIONS.has(bare)) return true;
  if (/^\p{Lu}$/u.test(core.slice(0, -1)) && core !== "I.") return true;
  if (/^(\p{L}\.){1,}\p{L}$/u.test(bare)) return true;
  if (bare === "no" && /^\d/.test(nextToken || "")) return true;
  return false;
}
function startsLowercase(token) {
  const core = token.replace(LEADING_PUNCT, "");
  const first = core.match(/\p{L}/u);
  if (!first || core.indexOf(first[0]) > 0) return false;
  return first[0] === first[0].toLowerCase() && first[0] !== first[0].toUpperCase();
}
function splitSentences(text, words = tokenize(text)) {
  const out = [];
  const source = String(text ?? "");
  let start = 0;
  for (let k = 0; k < words.length; k++) {
    const next = words[k + 1];
    if (!next) break;
    const gap = source.slice(words[k].end, next.start);
    const ended = SENTENCE_END.test(words[k].text) ? !isAbbreviation(words[k].text, next.text) : /[.!?…]/.test(gap);
    if (ended && !startsLowercase(next.text)) {
      out.push({ start, end: k + 1 });
      start = k + 1;
    }
  }
  if (words.length > start) out.push({ start, end: words.length });
  return out;
}
function sentenceIndexOf(sentences, wordIndex) {
  let lo = 0, hi = sentences.length - 1, found = -1;
  while (lo <= hi) {
    const mid = lo + hi >> 1;
    if (sentences[mid].start <= wordIndex) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}
function previousSentenceStart(sentences, wordIndex) {
  const s = sentenceIndexOf(sentences, wordIndex);
  if (s < 0) return 0;
  if (wordIndex - sentences[s].start > 2 || s === 0) return sentences[s].start;
  return sentences[s - 1].start;
}
function nextSentenceStart(sentences, wordIndex) {
  const s = sentenceIndexOf(sentences, wordIndex);
  if (s < 0) return sentences.length ? 0 : -1;
  return s + 1 < sentences.length ? sentences[s + 1].start : -1;
}
function speechChunkEnd(words, from, sentenceEnd, maxChars = MAX_CHUNK_CHARS) {
  let length = 0, lastFit = from + 1, lastClause = -1;
  for (let k = from; k < sentenceEnd; k++) {
    length += words[k].length + (k > from ? 1 : 0);
    if (length > maxChars && k > from) return lastClause > from ? lastClause : lastFit;
    lastFit = k + 1;
    if (CLAUSE_END.test(words[k])) lastClause = k + 1;
  }
  return sentenceEnd;
}
function buildUtterance(words, from, end) {
  const offsets = [];
  let text = "";
  for (let k = from; k < end; k++) {
    if (text) text += " ";
    offsets.push(text.length);
    text += words[k];
  }
  return { text, offsets };
}
function lastAtOrBefore(starts, value) {
  let lo = 0, hi = starts.length - 1, found = -1;
  while (lo <= hi) {
    const mid = lo + hi >> 1;
    if (starts[mid] <= value) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}
function wordAtChar(offsets, charIndex) {
  return Math.max(0, lastAtOrBefore(offsets, charIndex));
}
function wordUnits(word) {
  const letters = (String(word).match(WORD_CHARS) || []).length;
  let units = Math.min(Math.max(letters, 1), 14) + 1.5;
  if (SENTENCE_END.test(word)) units += 6;
  else if (CLAUSE_END.test(word)) units += 3;
  return units;
}
function estimateTimings(words, rate = 1, msPerUnit = MS_PER_UNIT) {
  const speed = rate > 0 ? rate : 1;
  let at = 0;
  return words.map((word) => {
    const start = at;
    at += wordUnits(word) * msPerUnit / speed;
    return { start, end: at };
  });
}
function calibrate(msPerUnit, estimatedMs, actualMs) {
  if (!(estimatedMs > 0) || !(actualMs > 0)) return msPerUnit;
  const target = msPerUnit * (actualMs / estimatedMs);
  const next = msPerUnit + (target - msPerUnit) * 0.5;
  return Math.min(Math.max(next, MS_PER_UNIT * 0.5), MS_PER_UNIT * 2);
}
function indexAtTime(timings, seconds) {
  let lo = 0, hi = timings.length - 1, found = -1;
  while (lo <= hi) {
    const mid = lo + hi >> 1;
    if (timings[mid].start <= seconds) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found;
}
function cleanTimings(words) {
  if (!Array.isArray(words)) return [];
  const out = [];
  for (const w of words) {
    const start = Number(w?.start);
    if (!Number.isFinite(start) || start < 0) break;
    const end = Number(w?.end);
    out.push({ start, end: Number.isFinite(end) && end >= start ? end : start });
  }
  return out;
}
var STORAGE_PREFIX = "read-along:pos:";
function storageName(key) {
  return STORAGE_PREFIX + String(key);
}
function serializePosition(index, total, now2 = Date.now()) {
  return JSON.stringify({ i: index, n: total, t: now2 });
}
function parsePosition(raw, total) {
  if (!raw || !(total > 0)) return null;
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!data || typeof data !== "object") return null;
  const { i, n } = data;
  if (!Number.isInteger(i) || i < 0) return null;
  if (!Number.isInteger(n) || n <= 0 || i >= n) return null;
  const index = n === total ? i : Math.round(i / n * total);
  return Math.min(Math.max(index, 0), total - 1);
}
function shouldOfferResume(index, total) {
  return Number.isInteger(index) && index >= 5 && index < total - 1;
}
function resumeIndex(sentences, index) {
  const s = sentenceIndexOf(sentences, index);
  return s < 0 ? index : sentences[s].start;
}
var QUALITY = /\b(premium|enhanced|natural|neural|siri)\b/i;
var COMPACT = /\bcompact\b/i;
var NOVELTY = /* @__PURE__ */ new Set([
  "albert",
  "bad news",
  "bahh",
  "bells",
  "boing",
  "bubbles",
  "cellos",
  "deranged",
  "good news",
  "hysterical",
  "jester",
  "organ",
  "pipe organ",
  "superstar",
  "trinoids",
  "whisper",
  "wobble",
  "zarvox",
  "fred",
  "junior",
  "kathy",
  "ralph",
  "princess",
  "eddy",
  "flo",
  "grandma",
  "grandpa",
  "reed",
  "rocko",
  "sandy",
  "shelley"
]);
function baseLang(lang) {
  return String(lang || "").toLowerCase().replace("_", "-").split("-")[0];
}
function plainName(name) {
  return String(name || "").replace(/\s*\(.*$/, "").trim().toLowerCase();
}
function scoreVoice(voice, lang = "en") {
  const want = String(lang || "en").toLowerCase().replace("_", "-");
  const have = String(voice?.lang || "").toLowerCase().replace("_", "-");
  let score = 0;
  if (baseLang(have) !== baseLang(want)) score -= 1e3;
  else if (have === want) score += 15;
  const name = String(voice?.name || "");
  if (QUALITY.test(name)) score += 40;
  if (COMPACT.test(name)) score -= 15;
  if (voice?.localService) score += 20;
  if (voice?.default) score += 10;
  if (NOVELTY.has(plainName(name))) score -= 80;
  return score;
}
function rankVoices(voices, lang = "en") {
  const seen = /* @__PURE__ */ new Set();
  const list = [];
  for (const v of voices || []) {
    const id = `${v?.name}|${v?.lang}`;
    if (!v || seen.has(id)) continue;
    seen.add(id);
    list.push(v);
  }
  return list.map((voice, order) => ({ voice, order, score: scoreVoice(voice, lang) })).sort((a, b) => b.score - a.score || a.order - b.order).map((x) => x.voice);
}
function voicesForLanguage(voices, lang = "en") {
  const ranked = rankVoices(voices, lang);
  const same = ranked.filter((v) => baseLang(v.lang) === baseLang(lang));
  return same.length ? same : ranked;
}
function pickVoice(voices, lang = "en", preferredName = "") {
  const ranked = rankVoices(voices, lang);
  if (preferredName) {
    const exact = ranked.find((v) => v.name === preferredName);
    if (exact) return exact;
  }
  return ranked[0] || null;
}
function shortVoiceName(name) {
  const short = String(name || "").replace(/\s+-\s+.*$/, "").replace(/^(Microsoft|Google)\s+/i, "").replace(/\s+Online\b/i, "").replace(/\s*\((Natural|Enhanced|Premium|Compact)\)/gi, "").trim();
  return short || String(name || "");
}
function clampSpeed(rate) {
  const value = Number(rate);
  if (!Number.isFinite(value)) return 1;
  return SPEEDS.reduce((best, s) => Math.abs(s - value) < Math.abs(best - value) ? s : best, 1);
}
function formatSpeed(rate) {
  return `${Number(rate)}\xD7`;
}
function formatRemaining(wordsLeft, rate = 1, wordsPerMinute = WORDS_PER_MINUTE) {
  const minutes = Math.max(0, wordsLeft) / (wordsPerMinute * (rate > 0 ? rate : 1));
  if (wordsLeft <= 0) return "Finished";
  if (minutes < 1) return "Under 1 min left";
  return `About ${Math.round(minutes)} min left`;
}
function splitParagraphs(text) {
  return String(text ?? "").replace(/\r\n?/g, "\n").split(/\n[ \t]*\n+/).map((p) => p.replace(/\s*\n\s*/g, " ").trim()).filter(Boolean);
}

// src/styles.js
var DARK = `
  --_accent: var(--ra-accent, #8fb4ff);
  --_on-accent: var(--ra-on-accent, #0e1726);
  --_hl: var(--ra-highlight, #5b4a14);
  --_bar-bg: var(--ra-bar-bg, #1d2026);
  --_bar-text: var(--ra-bar-text, #eceef2);
  --_bar-border: var(--ra-bar-border, #353a44);
  --_muted: var(--ra-bar-muted, #a3abb8);
  --_hover: var(--ra-bar-hover, #2a2e37);
  --_track: var(--ra-track, #3a404b);
  --_shadow: 0 1px 2px rgba(0, 0, 0, 0.4), 0 8px 24px rgba(0, 0, 0, 0.35);
`;
var SHADOW_CSS = `
:host {
  display: block;
  position: relative;
  --_accent: var(--ra-accent, #1f56c4);
  --_on-accent: var(--ra-on-accent, #ffffff);
  --_hl: var(--ra-highlight, #ffe28a);
  --_bar-bg: var(--ra-bar-bg, #ffffff);
  --_bar-text: var(--ra-bar-text, #1b1e24);
  --_bar-border: var(--ra-bar-border, #d5d9e0);
  --_muted: var(--ra-bar-muted, #586170);
  --_hover: var(--ra-bar-hover, #eef0f4);
  --_track: var(--ra-track, #dde1e7);
  --_shadow: 0 1px 2px rgba(16, 24, 40, 0.06), 0 8px 24px rgba(16, 24, 40, 0.1);
  --_font: var(--ra-font, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", sans-serif);
  --_radius: var(--ra-radius, 14px);
}
:host([hidden]) { display: none; }
:host([theme="dark"]) { ${DARK} }
@media (prefers-color-scheme: dark) {
  :host(:not([theme="light"]):not([theme="dark"])) { ${DARK} }
}
:host(:focus) { outline: none; }
:host(:focus-visible) { outline: 2px solid var(--_accent); outline-offset: 6px; border-radius: 4px; }

.root { position: relative; isolation: isolate; }
.text {
  color: var(--ra-text, inherit);
  background: var(--ra-bg, transparent);
  font-family: var(--ra-text-font, inherit);
}

/* The karaoke highlight: one box that slides from word to word. */
.hl {
  position: absolute;
  top: 0;
  left: 0;
  z-index: -1;
  width: 0;
  height: 0;
  border-radius: var(--ra-highlight-radius, 5px);
  background: var(--_hl);
  opacity: 0;
  pointer-events: none;
  transition: transform 140ms ease-out, width 140ms ease-out, height 140ms ease-out, opacity 140ms linear;
  will-change: transform;
}
.hl.on { opacity: 1; }
.hl.jump { transition: opacity 140ms linear; }

/* The control bar. */
.dock {
  position: sticky;
  bottom: 0;
  z-index: 2;
  margin-top: 20px;
  padding: 0 env(safe-area-inset-right, 0px) max(10px, env(safe-area-inset-bottom, 0px)) env(safe-area-inset-left, 0px);
  container-type: inline-size;
  font-family: var(--_font);
  font-size: 15px;
  line-height: 1.3;
  color: var(--_bar-text);
  pointer-events: none;
}
:host([controls="top"]) .root { display: flex; flex-direction: column; }
:host([controls="top"]) .dock {
  order: -1;
  top: 0;
  bottom: auto;
  margin: 0 0 20px;
  padding: max(12px, env(safe-area-inset-top, 0px)) env(safe-area-inset-right, 0px) 0 env(safe-area-inset-left, 0px);
}
:host([controls="none"]) .dock { display: none; }

.panel {
  pointer-events: auto;
  background: var(--_bar-bg);
  border: 1px solid var(--_bar-border);
  border-radius: var(--_radius);
  box-shadow: var(--_shadow);
}
.notice {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 4px 4px 4px 14px;
  border-bottom: 1px solid var(--_bar-border);
}
.notice[hidden] { display: none; }
.notice .status { flex: 1; min-width: 0; }
.notice .msg { margin: 0; padding: 8px 0; }
.bar { display: flex; align-items: center; gap: 4px; padding: 6px; }

button {
  font: inherit;
  color: inherit;
  margin: 0;
  border: 0;
  background: transparent;
  cursor: pointer;
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
}
button:focus { outline: none; }
button:focus-visible, .slider:focus-visible { outline: 2px solid var(--_accent); outline-offset: 2px; }

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex: none;
  min-width: 44px;
  min-height: 44px;
  padding: 0 10px;
  border-radius: 10px;
  transition: background-color 100ms linear;
}
.btn.icon { padding: 0; width: 44px; }
.btn:active { background: var(--_hover); }
@media (hover: hover) { .btn:hover { background: var(--_hover); } }
.btn[aria-disabled="true"] { opacity: 0.45; cursor: default; }
.btn.play { background: var(--_accent); color: var(--_on-accent); border-radius: 50%; margin: 0 2px; }
.btn.play:active { background: var(--_accent); filter: brightness(0.92); }
@media (hover: hover) { .btn.play:hover { background: var(--_accent); filter: brightness(0.92); } }
.btn.link {
  justify-content: flex-start;
  flex: 1;
  min-width: 0;
  padding: 0 10px;
  margin-left: -10px;
  color: var(--_accent);
  font-weight: 600;
  text-align: left;
}
.speed { min-width: 56px; font-weight: 600; font-variant-numeric: tabular-nums; }
.voice-name { max-width: 9em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
svg { width: 22px; height: 22px; flex: none; display: block; }
.caret { width: 14px; height: 14px; color: var(--_muted); }

.progress { display: flex; align-items: center; gap: 12px; flex: 1; min-width: 0; padding: 0 8px; }
.slider {
  position: relative;
  flex: 1;
  min-width: 60px;
  height: 44px;
  border-radius: 8px;
  cursor: pointer;
  touch-action: none;
  -webkit-tap-highlight-color: transparent;
}
.slider:focus { outline: none; }
.track, .fill { position: absolute; left: 0; top: 50%; height: 4px; margin-top: -2px; border-radius: 2px; }
.track { right: 0; background: var(--_track); }
.fill { width: 100%; background: var(--_accent); transform-origin: left center; transform: scaleX(0); transition: transform 140ms linear; }
.thumb {
  position: absolute;
  top: 50%;
  left: 0;
  width: 14px;
  height: 14px;
  margin: -7px 0 0 -7px;
  border-radius: 50%;
  background: var(--_accent);
  transition: left 140ms linear;
}
.slider.dragging .fill, .slider.dragging .thumb { transition: none; }
.remaining { flex: none; color: var(--_muted); font-size: 13px; font-variant-numeric: tabular-nums; white-space: nowrap; }
.spacer { display: none; flex: 1; }

/* Speed and voice menus. */
.menu-wrap { position: relative; flex: none; }
.menu-wrap[hidden] { display: none; }
.menu {
  position: absolute;
  right: 0;
  bottom: calc(100% + 10px);
  z-index: 3;
  box-sizing: border-box;
  width: max-content;
  min-width: 132px;
  max-width: min(320px, calc(100vw - 24px));
  max-height: 320px;
  overflow-y: auto;
  overscroll-behavior: contain;
  -webkit-overflow-scrolling: touch;
  padding: 4px;
  background: var(--_bar-bg);
  border: 1px solid var(--_bar-border);
  border-radius: 12px;
  box-shadow: var(--_shadow);
}
.menu.down { bottom: auto; top: calc(100% + 10px); }
.menu[hidden] { display: none; }
.item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 44px;
  padding: 6px 12px 6px 8px;
  border-radius: 8px;
  text-align: left;
}
.item:active, .item:focus-visible { background: var(--_hover); }
@media (hover: hover) { .item:hover { background: var(--_hover); } }
.item svg { width: 18px; height: 18px; color: var(--_accent); visibility: hidden; }
.item[aria-checked="true"] svg { visibility: visible; }
.item[aria-checked="true"] .label { font-weight: 600; }
.item .label { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.item .hint { flex: none; color: var(--_muted); font-size: 12px; }
.item.more { color: var(--_accent); font-weight: 600; }
.menu-note { margin: 0; padding: 10px 12px; color: var(--_muted); max-width: 240px; }

.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

@container (max-width: 540px) {
  .bar { flex-wrap: wrap; }
  .progress { order: -1; flex: 0 0 100%; box-sizing: border-box; }
  .spacer { display: block; }
  .voice-name { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .hl, .hl.jump, .fill, .thumb, .btn { transition: none; }
}
`;
var LIGHT_CSS = `
read-along [data-ra-w] { cursor: pointer; -webkit-tap-highlight-color: transparent; }
read-along [data-ra-w].ra-now { color: var(--ra-highlight-text, inherit); }
read-along:not(:defined) { display: block; }
`;

// src/read-along.js
var PREFS_KEY = "read-along:prefs";
var SVG_NS = "http://www.w3.org/2000/svg";
var USER_SCROLL_PAUSE_MS = 4e3;
var SAVE_EVERY_MS = 1e3;
var START_TIMEOUT_MS = 6e3;
var MESSAGES = {
  unsupported: "This browser cannot read text aloud. Try a current version of Safari, Chrome, Edge or Firefox.",
  noVoices: "This browser has no reading voices installed. On iPhone or iPad: Settings > Accessibility > Spoken Content > Voices. On a computer: add a voice in the system speech settings, then reload this page.",
  tapPlay: "Tap play to start listening.",
  noStart: "Reading did not start. Press play to try again, or pick another voice from the voice menu.",
  network: "This voice needs the internet and could not be reached. Pick another voice from the voice menu.",
  voiceFailed: "This voice could not read the text. Pick another voice from the voice menu.",
  audioBusy: "The sound output is busy. Close other apps that are playing sound, then press play.",
  stopped: "Reading stopped unexpectedly. Press play to continue.",
  empty: "There is no text to read here yet.",
  audioLoad: "The audio file could not be loaded. Check that its address is right and that you are online, then press play.",
  audioFormat: "This browser cannot play this audio file. Try an MP3 or M4A file.",
  mismatch: (timings, words) => `The audio has timings for ${timings} words but the text has ${words}. The highlight may not line up with the sound.`
};
var BLOCK_TAGS = /* @__PURE__ */ new Set([
  "P",
  "DIV",
  "H1",
  "H2",
  "H3",
  "H4",
  "H5",
  "H6",
  "LI",
  "BLOCKQUOTE",
  "SECTION",
  "ARTICLE",
  "ASIDE",
  "HEADER",
  "FOOTER",
  "MAIN",
  "NAV",
  "DT",
  "DD",
  "PRE",
  "FIGURE",
  "FIGCAPTION",
  "TD",
  "TH",
  "CAPTION",
  "SUMMARY",
  "DETAILS",
  "ADDRESS",
  "UL",
  "OL",
  "DL",
  "TABLE",
  "TR",
  "HR"
]);
var SKIP_TAGS = /* @__PURE__ */ new Set([
  "SCRIPT",
  "STYLE",
  "TEMPLATE",
  "NOSCRIPT",
  "TEXTAREA",
  "SELECT",
  "BUTTON",
  "INPUT",
  "SVG",
  "MATH",
  "IFRAME",
  "OBJECT",
  "CANVAS",
  "AUDIO",
  "VIDEO"
]);
var INTERACTIVE = 'a[href], button, input, textarea, select, summary, label, [contenteditable=""], [contenteditable="true"]';
var ICONS = {
  play: [["path", { d: "M8 5.6v12.8a1 1 0 0 0 1.52.85l10.4-6.4a1 1 0 0 0 0-1.7L9.52 4.75A1 1 0 0 0 8 5.6z", fill: "currentColor" }]],
  pause: [
    ["rect", { x: 6.5, y: 5, width: 4, height: 14, rx: 1.2, fill: "currentColor" }],
    ["rect", { x: 13.5, y: 5, width: 4, height: 14, rx: 1.2, fill: "currentColor" }]
  ],
  back: [
    ["rect", { x: 5, y: 6, width: 2.4, height: 12, rx: 1, fill: "currentColor" }],
    ["path", { d: "M19 7.1v9.8a.8.8 0 0 1-1.24.67l-7.5-4.9a.8.8 0 0 1 0-1.34l7.5-4.9A.8.8 0 0 1 19 7.1z", fill: "currentColor" }]
  ],
  forward: [
    ["rect", { x: 16.6, y: 6, width: 2.4, height: 12, rx: 1, fill: "currentColor" }],
    ["path", { d: "M5 7.1v9.8a.8.8 0 0 0 1.24.67l7.5-4.9a.8.8 0 0 0 0-1.34l-7.5-4.9A.8.8 0 0 0 5 7.1z", fill: "currentColor" }]
  ],
  voice: [["path", { d: "M4 10.5v3M8 7.5v9M12 4.5v15M16 8v8M20 10.5v3", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", fill: "none" }]],
  check: [["path", { d: "M5 12.5l4.5 4.5L19 7.5", stroke: "currentColor", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" }]],
  close: [["path", { d: "M6.5 6.5l11 11M17.5 6.5l-11 11", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", fill: "none" }]],
  caret: [["path", { d: "M6 9.5l6 6 6-6", stroke: "currentColor", "stroke-width": 2.4, "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" }]]
};
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === false || value == null) continue;
    if (key === "class") el.className = value;
    else if (key === "text") el.textContent = value;
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  el.append(...children.filter((c) => c != null));
  return el;
}
function icon(name, className) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  if (className) svg.setAttribute("class", className);
  for (const [tag, attrs] of ICONS[name]) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, String(value));
    svg.append(node);
  }
  return svg;
}
function readPrefs() {
  try {
    const data = JSON.parse(localStorage.getItem(PREFS_KEY) || "{}");
    return data && typeof data === "object" ? data : {};
  } catch {
    return {};
  }
}
function writePrefs(patch) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify({ ...readPrefs(), ...patch }));
  } catch {
  }
}
var styledRoots = typeof WeakSet !== "undefined" ? /* @__PURE__ */ new WeakSet() : null;
function styleWords(root) {
  if (!root || styledRoots.has(root)) return;
  styledRoots.add(root);
  try {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(LIGHT_CSS);
    root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet];
  } catch {
    const style = h("style", { text: LIGHT_CSS });
    (root.head || root).append(style);
  }
}
var reducedMotion = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
var now = () => typeof performance !== "undefined" ? performance.now() : Date.now();
var active = null;
var Base = typeof HTMLElement !== "undefined" ? HTMLElement : class {
};
var ReadAlong = class extends Base {
  static get observedAttributes() {
    return ["storage-key", "rate", "voice", "lang"];
  }
  constructor() {
    super();
    this._words = [];
    this._texts = [];
    this._sentences = [];
    this._spanIndex = /* @__PURE__ */ new WeakMap();
    this._index = -1;
    this._playing = false;
    this._gen = 0;
    this._rate = 1;
    this._voices = [];
    this._voice = null;
    this._voiceName = "";
    this._showAllVoices = false;
    this._msPerUnit = MS_PER_UNIT;
    this._audioConfig = null;
    this._audio = null;
    this._timings = [];
    this._timers = /* @__PURE__ */ new Set();
    this._userScrollUntil = 0;
    this._autoScrollUntil = 0;
    this._lastSave = 0;
    this._resumeAt = -1;
    this._openMenu = null;
    this._hl = { x: 0, y: 0, shown: false };
    this._spoken = false;
    this._connected = false;
    this._build();
  }
  // ---- Public API ----
  /** The text being read. Setting it replaces the content; it is added as text, never parsed as HTML. */
  get text() {
    return this._texts.join(" ");
  }
  set text(value) {
    const paragraphs = splitParagraphs(value);
    this.replaceChildren(...paragraphs.map((p) => h("p", { text: p })));
    if (this._connected) this._scan();
  }
  /** Bring-your-own audio: { src, words: [{ start, end }, ...] } in seconds. Set to null to go back to the browser voice. */
  get audio() {
    return this._audioConfig;
  }
  set audio(value) {
    const ok = value && typeof value.src === "string" && value.src && Array.isArray(value.words);
    this._audioConfig = ok ? { src: value.src, words: value.words } : null;
    this._setupAudio();
  }
  /** Reading speed, 0.75 to 2. */
  get rate() {
    return this._rate;
  }
  set rate(value) {
    this._setRate(value, false);
  }
  /** Name of the browser voice in use (speech engine only). */
  get voice() {
    return this._voice ? this._voice.name : this._voiceName;
  }
  set voice(name) {
    this._setVoice(String(name || ""), false);
  }
  /** Index of the current word, or -1 when nothing has been read yet. */
  get index() {
    return this._index;
  }
  get playing() {
    return this._playing;
  }
  get wordCount() {
    return this._words.length;
  }
  /** Sentences as { start, end } word-index ranges (end exclusive). */
  get sentences() {
    return this._sentences.map((s) => ({ ...s }));
  }
  play() {
    if (this._playing) return;
    if (!this._words.length) {
      this._say(MESSAGES.empty);
      return;
    }
    if (active && active !== this) active.pause();
    active = this;
    this._hideResume();
    this._playing = true;
    if (this._index < 0 || this._index >= this._words.length) this._setCurrent(0);
    this._render();
    this._emit("ra-play");
    this._start();
  }
  pause() {
    if (!this._playing) return;
    this._playing = false;
    this._halt();
    this._save(true);
    this._render();
    this._emit("ra-pause");
  }
  toggle() {
    if (this._playing) this.pause();
    else this.play();
  }
  /** Move to a word. Keeps playing if it was playing. */
  seek(index) {
    const n = this._words.length;
    if (!n) return;
    const target = Math.min(Math.max(Math.trunc(Number(index)) || 0, 0), n - 1);
    this._hideResume();
    this._setCurrent(target);
    if (this._playing) this._start();
    else {
      this._syncAudioTime();
      this._save(true);
    }
  }
  /** Back one sentence. */
  back() {
    if (this._words.length) this.seek(previousSentenceStart(this._sentences, Math.max(this._index, 0)));
  }
  /** Forward one sentence. */
  forward() {
    const next = nextSentenceStart(this._sentences, Math.max(this._index, 0));
    if (next >= 0) this.seek(next);
  }
  /** Re-read the element's content after you change it by hand. Normally automatic. */
  refresh() {
    this._scan();
  }
  // ---- Lifecycle ----
  connectedCallback() {
    this._connected = true;
    if (!this.hasAttribute("tabindex")) this.setAttribute("tabindex", "0");
    if (!this.hasAttribute("role")) this.setAttribute("role", "group");
    if (!this.hasAttribute("aria-label") && !this.hasAttribute("aria-labelledby")) this.setAttribute("aria-label", "Text with read aloud");
    styleWords(this.getRootNode());
    const prefs = readPrefs();
    if (!this._rateSet) this._rate = clampSpeed(this.getAttribute("rate") ?? prefs.rate ?? 1);
    if (!this._voiceName) this._voiceName = this.getAttribute("voice") || prefs.voice || "";
    for (const prop of ["text", "audio", "rate", "voice"]) {
      if (Object.prototype.hasOwnProperty.call(this, prop)) {
        const value = this[prop];
        delete this[prop];
        this[prop] = value;
      }
    }
    this._observer = new MutationObserver(() => this._scanSoon());
    this._scan();
    this._resize = new ResizeObserver(() => this._moveHighlight(false));
    this._resize.observe(this._root);
    this._onUserScroll = () => {
      this._userScrollUntil = now() + USER_SCROLL_PAUSE_MS;
    };
    this._onScroll = () => {
      if (now() > this._autoScrollUntil) this._onUserScroll();
    };
    this._onScrollKey = (e) => {
      if (["PageUp", "PageDown", "Home", "End", "ArrowUp", "ArrowDown"].includes(e.key)) this._onUserScroll();
    };
    this._onPageHide = () => {
      this._save(true);
      if (this._playing) this.pause();
    };
    this._onVisibility = () => {
      if (document.visibilityState === "hidden") this._save(true);
    };
    this._onOutside = (e) => {
      if (this._openMenu && !e.composedPath().includes(this._openMenu.wrap)) this._closeMenu(false);
    };
    addEventListener("wheel", this._onUserScroll, { passive: true });
    addEventListener("touchmove", this._onUserScroll, { passive: true });
    addEventListener("keydown", this._onScrollKey);
    addEventListener("scroll", this._onScroll, { passive: true, capture: true });
    addEventListener("pagehide", this._onPageHide);
    document.addEventListener("visibilitychange", this._onVisibility);
    document.addEventListener("pointerdown", this._onOutside, true);
    this._watchVoices();
    this._render();
  }
  disconnectedCallback() {
    this._connected = false;
    if (this._playing) this.pause();
    if (active === this) active = null;
    this._observer?.disconnect();
    this._resize?.disconnect();
    removeEventListener("wheel", this._onUserScroll);
    removeEventListener("touchmove", this._onUserScroll);
    removeEventListener("keydown", this._onScrollKey);
    removeEventListener("scroll", this._onScroll, { capture: true });
    removeEventListener("pagehide", this._onPageHide);
    document.removeEventListener("visibilitychange", this._onVisibility);
    document.removeEventListener("pointerdown", this._onOutside, true);
    this._unwatchVoices?.();
    clearTimeout(this._scanTimer);
  }
  attributeChangedCallback(name, before, value) {
    if (!this._connected || before === value) return;
    if (name === "rate") this._setRate(value ?? 1, false);
    else if (name === "voice") this._setVoice(value || "", false);
    else if (name === "lang") {
      this._chooseVoice();
      this._render();
    } else if (name === "storage-key") this._offerResume();
  }
  // ---- Building the controls ----
  _build() {
    const root = this.attachShadow({ mode: "open" });
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(SHADOW_CSS);
      root.adoptedStyleSheets = [sheet];
    } catch {
      root.append(h("style", { text: SHADOW_CSS }));
    }
    const button = (className, label, iconName, onClick) => {
      const b = h("button", { type: "button", class: `btn ${className}`, "aria-label": label, part: "button" });
      if (iconName) b.append(icon(iconName));
      b.addEventListener("click", onClick);
      return b;
    };
    this._hlEl = h("div", { class: "hl", part: "highlight", "aria-hidden": "true" });
    this._playBtn = button("icon play", "Play", "play", () => this.toggle());
    this._backBtn = button("icon", "Back one sentence", "back", () => this.back());
    this._fwdBtn = button("icon", "Forward one sentence", "forward", () => this.forward());
    this._fill = h("div", { class: "fill" });
    this._thumb = h("div", { class: "thumb" });
    this._slider = h("div", {
      class: "slider",
      part: "progress",
      role: "slider",
      tabindex: "0",
      "aria-label": "Reading progress",
      "aria-valuemin": "0",
      "aria-valuemax": "0",
      "aria-valuenow": "0"
    }, h("div", { class: "track" }), this._fill, this._thumb);
    this._remaining = h("span", { class: "remaining", "aria-hidden": "true" });
    this._wireSlider();
    this._speedMenu = this._makeMenu("speed", "Reading speed", () => this._speedItems());
    this._voiceMenu = this._makeMenu("voice", "Voice", () => this._voiceItems());
    this._voiceLabel = h("span", { class: "voice-name" });
    this._voiceMenu.button.append(icon("voice"), this._voiceLabel, icon("caret", "caret"));
    this._speedLabel = h("span");
    this._speedMenu.button.append(this._speedLabel);
    this._resumeBtn = h("button", { type: "button", class: "btn link", part: "resume", text: "Continue from where you stopped" });
    this._resumeBtn.addEventListener("click", () => {
      const at = this._resumeAt;
      this._hideResume();
      if (at >= 0) {
        this._userScrollUntil = 0;
        this.seek(at);
        this.play();
      }
    });
    this._resumeRow = h(
      "div",
      { class: "notice", hidden: true },
      this._resumeBtn,
      button("icon", "Dismiss", "close", () => {
        this._hideResume();
        this._playBtn.focus();
      })
    );
    this._statusText = h("p", { class: "msg" });
    this._statusRow = h(
      "div",
      { class: "notice", hidden: true },
      h("div", { class: "status", role: "status", "aria-live": "polite" }, this._statusText),
      button("icon", "Dismiss message", "close", () => {
        this._say("");
        this._playBtn.focus();
      })
    );
    this._dock = h(
      "div",
      { class: "dock", part: "controls" },
      h(
        "div",
        { class: "panel", role: "toolbar", "aria-label": "Read aloud controls" },
        this._statusRow,
        this._resumeRow,
        h(
          "div",
          { class: "bar" },
          this._backBtn,
          this._playBtn,
          this._fwdBtn,
          h("div", { class: "progress" }, this._slider, this._remaining),
          h("div", { class: "spacer" }),
          this._speedMenu.wrap,
          this._voiceMenu.wrap
        )
      )
    );
    this._root = h("div", { class: "root" }, this._hlEl, h("div", { class: "text", part: "text" }, h("slot")), this._dock);
    root.append(this._root);
    this.addEventListener("click", (e) => this._onClick(e));
    this.addEventListener("keydown", (e) => this._onKey(e));
  }
  _makeMenu(name, label, getItems) {
    const button = h("button", {
      type: "button",
      class: `btn ${name}`,
      part: "button",
      "aria-haspopup": "menu",
      "aria-expanded": "false",
      "aria-label": label
    });
    const list = h("div", { class: "menu", part: "menu", role: "menu", "aria-label": label, hidden: true });
    const wrap = h("div", { class: "menu-wrap" }, button, list);
    const menu = { name, button, list, wrap, getItems };
    button.addEventListener("click", () => {
      if (this._openMenu === menu) this._closeMenu(true);
      else this._showMenu(menu);
    });
    button.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        this._showMenu(menu);
      }
    });
    list.addEventListener("keydown", (e) => this._onMenuKey(e, menu));
    return menu;
  }
  _showMenu(menu) {
    if (this._openMenu) this._closeMenu(false);
    this._fillMenu(menu);
    const rect = menu.button.getBoundingClientRect();
    const above = rect.top - 22, below = innerHeight - rect.bottom - 22;
    const down = below > above;
    menu.list.classList.toggle("down", down);
    menu.list.style.maxHeight = `${Math.max(140, Math.min(320, down ? below : above))}px`;
    menu.list.hidden = false;
    menu.button.setAttribute("aria-expanded", "true");
    this._openMenu = menu;
    const items = [...menu.list.querySelectorAll(".item")];
    (items.find((i) => i.getAttribute("aria-checked") === "true") || items[0])?.focus();
  }
  _fillMenu(menu) {
    menu.list.replaceChildren(...menu.getItems());
  }
  _closeMenu(refocus) {
    const menu = this._openMenu;
    if (!menu) return;
    this._openMenu = null;
    menu.list.hidden = true;
    menu.button.setAttribute("aria-expanded", "false");
    if (refocus) menu.button.focus();
  }
  _onMenuKey(e, menu) {
    const items = [...menu.list.querySelectorAll(".item")];
    const at = items.indexOf(this.shadowRoot.activeElement);
    let to = -1;
    if (e.key === "ArrowDown") to = (at + 1) % items.length;
    else if (e.key === "ArrowUp") to = (at - 1 + items.length) % items.length;
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = items.length - 1;
    else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      this._closeMenu(true);
      return;
    } else if (e.key === "Tab") {
      this._closeMenu(false);
      return;
    } else if (e.key.length === 1 && e.key !== " ") {
      const letter = e.key.toLowerCase();
      const order = [...items.slice(at + 1), ...items.slice(0, at + 1)];
      to = items.indexOf(order.find((i) => i.textContent.trim().toLowerCase().startsWith(letter)));
    }
    if (to >= 0 && items[to]) {
      e.preventDefault();
      items[to].focus();
    }
  }
  _menuItem(label, checked, onSelect, hint) {
    const item = h(
      "button",
      { type: "button", class: "item", role: "menuitemradio", "aria-checked": String(checked), tabindex: "-1" },
      icon("check"),
      h("span", { class: "label", text: label }),
      hint ? h("span", { class: "hint", text: hint }) : null
    );
    item.addEventListener("click", onSelect);
    return item;
  }
  _speedItems() {
    return SPEEDS.map((s) => this._menuItem(formatSpeed(s), s === this._rate, () => {
      this._setRate(s, true);
      this._closeMenu(true);
    }));
  }
  _voiceItems() {
    const lang = this._lang();
    const list = this._showAllVoices ? rankVoices(this._voices, lang) : voicesForLanguage(this._voices, lang);
    if (!list.length) return [h("p", { class: "menu-note", text: "No reading voices were found in this browser." })];
    const items = list.map((v) => this._menuItem(v.name, v === this._voice, () => {
      this._setVoice(v.name, true);
      this._closeMenu(true);
    }, v.lang));
    if (!this._showAllVoices && list.length < rankVoices(this._voices, lang).length) {
      const more = h(
        "button",
        { type: "button", class: "item more", role: "menuitem", tabindex: "-1" },
        icon("check"),
        h("span", { class: "label", text: "Show voices in other languages" })
      );
      more.addEventListener("click", () => {
        this._showAllVoices = true;
        this._fillMenu(this._voiceMenu);
        this._voiceMenu.list.querySelector('.item[aria-checked="true"], .item')?.focus();
      });
      items.push(more);
    }
    return items;
  }
  _wireSlider() {
    const slider = this._slider;
    let resume = false;
    const indexAt = (e) => {
      const rect = slider.getBoundingClientRect();
      const f = Math.min(Math.max((e.clientX - rect.left) / Math.max(rect.width, 1), 0), 1);
      const raw = Math.round(f * (this._words.length - 1));
      return resumeIndex(this._sentences, raw);
    };
    slider.addEventListener("pointerdown", (e) => {
      if (!this._words.length || e.pointerType === "mouse" && e.button !== 0) return;
      e.preventDefault();
      slider.focus();
      try {
        slider.setPointerCapture(e.pointerId);
      } catch {
      }
      slider.classList.add("dragging");
      resume = this._playing;
      if (resume) this._halt();
      this._hideResume();
      this._userScrollUntil = 0;
      this._setCurrent(indexAt(e));
    });
    slider.addEventListener("pointermove", (e) => {
      if (slider.classList.contains("dragging")) this._setCurrent(indexAt(e));
    });
    const done = () => {
      if (!slider.classList.contains("dragging")) return;
      slider.classList.remove("dragging");
      if (resume && this._playing) this._start();
      else {
        this._syncAudioTime();
        this._save(true);
      }
      resume = false;
    };
    slider.addEventListener("pointerup", done);
    slider.addEventListener("pointercancel", done);
    slider.addEventListener("keydown", (e) => {
      const n = this._words.length;
      if (!n) return;
      const jump = (sentences) => {
        const s = Math.max(sentenceIndexOf(this._sentences, Math.max(this._index, 0)), 0);
        const to = Math.min(Math.max(s + sentences, 0), this._sentences.length - 1);
        this.seek(this._sentences[to].start);
      };
      if (e.key === "ArrowLeft" || e.key === "ArrowDown") this.back();
      else if (e.key === "ArrowRight" || e.key === "ArrowUp") this.forward();
      else if (e.key === "PageDown") jump(-10);
      else if (e.key === "PageUp") jump(10);
      else if (e.key === "Home") this.seek(0);
      else if (e.key === "End") this.seek(this._sentences[this._sentences.length - 1].start);
      else return;
      e.preventDefault();
      e.stopPropagation();
    });
  }
  // ---- Turning the content into words ----
  _scanSoon() {
    clearTimeout(this._scanTimer);
    this._scanTimer = setTimeout(() => this._scan(), 30);
  }
  _scan() {
    const wasPlaying = this._playing;
    if (wasPlaying) {
      this._playing = false;
      this._halt();
    }
    this._observer?.disconnect();
    for (const span of this.querySelectorAll("[data-ra-w]")) span.replaceWith(...span.childNodes);
    this.normalize();
    const blocks = [];
    let current = null;
    const blockOf = (node) => {
      let el = node.parentNode;
      while (el && el !== this && !BLOCK_TAGS.has(el.nodeName)) el = el.parentNode;
      return el || this;
    };
    const walker = document.createTreeWalker(this, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => {
        if (node.nodeType === Node.TEXT_NODE) return NodeFilter.FILTER_ACCEPT;
        if (SKIP_TAGS.has(node.nodeName.toUpperCase()) || node.hasAttribute("data-ra-skip") || node.hasAttribute("hidden") || node.getAttribute("aria-hidden") === "true" || node.hasAttribute("slot")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType !== Node.TEXT_NODE) {
        if (node.nodeName === "BR" && current) current.text += "\n";
        else if (BLOCK_TAGS.has(node.nodeName)) current = null;
        continue;
      }
      const owner = blockOf(node);
      if (!current || current.owner !== owner) {
        current = { owner, text: "", nodes: [] };
        blocks.push(current);
      }
      current.nodes.push({ node, start: current.text.length });
      current.text += node.data;
    }
    const words = [], sentences = [];
    this._spanIndex = /* @__PURE__ */ new WeakMap();
    for (const block of blocks) {
      const tokens = tokenize(block.text);
      if (!tokens.length) continue;
      const base = words.length;
      for (const s of splitSentences(block.text, tokens)) sentences.push({ start: base + s.start, end: base + s.end });
      const entries = tokens.map((t) => ({ text: t.text, els: [] }));
      let k = 0;
      for (const { node, start } of block.nodes) {
        const end = start + node.data.length;
        while (k < tokens.length && tokens[k].end <= start) k++;
        if (k >= tokens.length || tokens[k].start >= end) continue;
        const frag = document.createDocumentFragment();
        let at = start;
        for (let j = k; j < tokens.length && tokens[j].start < end; j++) {
          const from = Math.max(tokens[j].start, start), to = Math.min(tokens[j].end, end);
          if (from > at) frag.append(block.text.slice(at, from));
          const span = document.createElement("span");
          span.setAttribute("data-ra-w", "");
          span.textContent = block.text.slice(from, to);
          this._spanIndex.set(span, base + j);
          entries[j].els.push(span);
          frag.append(span);
          at = to;
        }
        if (at < end) frag.append(block.text.slice(at, end));
        node.replaceWith(frag);
      }
      words.push(...entries);
    }
    this._words = words;
    this._texts = words.map((w) => w.text);
    this._sentences = sentences;
    this._index = -1;
    this._hl.shown = false;
    this._hlEl.classList.remove("on");
    this._checkTimings();
    this._offerResume();
    this._render();
    if (this._observer && this._connected) {
      this._observer.takeRecords();
      this._observer.observe(this, { childList: true, subtree: true, characterData: true });
    }
    if (wasPlaying) {
      this._render();
      this._emit("ra-pause");
    }
  }
  // ---- Current word, highlight, scrolling ----
  _setCurrent(index) {
    if (index === this._index) return;
    const previous = this._words[this._index];
    if (previous) for (const el of previous.els) el.classList.remove("ra-now");
    this._index = index;
    const word = this._words[index];
    if (word) for (const el of word.els) el.classList.add("ra-now");
    const rect = this._moveHighlight(true);
    this._renderProgress();
    if (word) {
      this._emit("ra-position", { index, word: word.text });
      this._save(false);
      if (rect) this._autoScroll(word, rect);
    }
  }
  _wordRect(word) {
    let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
    for (const el of word.els) {
      const r = el.getBoundingClientRect();
      if (!r.width && !r.height) continue;
      left = Math.min(left, r.left);
      top = Math.min(top, r.top);
      right = Math.max(right, r.right);
      bottom = Math.max(bottom, r.bottom);
    }
    return left === Infinity ? null : { left, top, right, bottom, width: right - left, height: bottom - top };
  }
  _moveHighlight(animate) {
    const word = this._words[this._index];
    const box = this._hlEl;
    const rect = word ? this._wordRect(word) : null;
    if (!rect) {
      box.classList.remove("on");
      this._hl.shown = false;
      return null;
    }
    const origin = this._root.getBoundingClientRect();
    const x = rect.left - origin.left - 3, y = rect.top - origin.top - 1;
    const slide = animate && this._hl.shown && Math.abs(y - this._hl.y) < 2;
    box.classList.toggle("jump", !slide);
    box.style.transform = `translate3d(${x.toFixed(1)}px, ${y.toFixed(1)}px, 0)`;
    box.style.width = `${(rect.width + 6).toFixed(1)}px`;
    box.style.height = `${(rect.height + 2).toFixed(1)}px`;
    box.classList.add("on");
    this._hl = { x, y, shown: true };
    return rect;
  }
  _autoScroll(word, rect) {
    if (this.getAttribute("autoscroll") === "off" || now() < this._userScrollUntil) return;
    const dock = this.getAttribute("controls") === "none" ? 0 : this._dock.getBoundingClientRect().height;
    const topEdge = this.getAttribute("controls") === "top" ? dock + 24 : 24;
    const bottomEdge = innerHeight - (this.getAttribute("controls") === "top" ? 24 : dock + 24);
    if (rect.top >= topEdge && rect.bottom <= bottomEdge) return;
    this._autoScrollUntil = now() + 1e3;
    word.els[0].scrollIntoView({ block: "center", inline: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
  }
  // ---- Remembering the position ----
  _storageKey() {
    const key = this.getAttribute("storage-key");
    return key ? storageName(key) : null;
  }
  _save(force) {
    const key = this._storageKey();
    if (!key || this._index < 0) return;
    const t = now();
    if (!force && t - this._lastSave < SAVE_EVERY_MS) return;
    this._lastSave = t;
    try {
      localStorage.setItem(key, serializePosition(this._index, this._words.length));
    } catch {
    }
  }
  _forget() {
    const key = this._storageKey();
    if (!key) return;
    try {
      localStorage.removeItem(key);
    } catch {
    }
  }
  _offerResume() {
    this._resumeAt = -1;
    const key = this._storageKey();
    let stored = null;
    if (key) {
      try {
        stored = localStorage.getItem(key);
      } catch {
        stored = null;
      }
    }
    const index = parsePosition(stored, this._words.length);
    if (index !== null && shouldOfferResume(index, this._words.length) && !this._playing && this._index < 0) {
      this._resumeAt = resumeIndex(this._sentences, index);
    }
    this._resumeRow.hidden = this._resumeAt < 0;
  }
  _hideResume() {
    this._resumeAt = -1;
    this._resumeRow.hidden = true;
  }
  // ---- Playback ----
  _later(fn, ms) {
    const id = setTimeout(() => {
      this._timers.delete(id);
      fn();
    }, ms);
    this._timers.add(id);
    return id;
  }
  _clearTimers() {
    for (const id of this._timers) clearTimeout(id);
    this._timers.clear();
    cancelAnimationFrame(this._raf);
    clearInterval(this._keepAlive);
  }
  /** Start (or restart) sound from the current word. */
  _start() {
    if (this._audio) this._playAudio();
    else this._speak(this._index);
  }
  /** Stop sound without changing the playing flag. */
  _halt() {
    this._gen++;
    this._clearTimers();
    if (this._audio) this._audio.pause();
    else if (typeof speechSynthesis !== "undefined" && active === this) speechSynthesis.cancel();
  }
  _stopWith(message) {
    const was = this._playing;
    this._playing = false;
    this._halt();
    if (message) this._say(message);
    this._render();
    if (was) this._emit("ra-pause");
  }
  _finish() {
    this._playing = false;
    this._halt();
    this._forget();
    this._setCurrent(-1);
    this._render();
    this._emit("ra-end");
  }
  // Engine 1: the browser's own voices.
  _speak(from) {
    const synth = typeof speechSynthesis !== "undefined" ? speechSynthesis : null;
    if (!synth || typeof SpeechSynthesisUtterance === "undefined") {
      this._stopWith(MESSAGES.unsupported);
      return;
    }
    const gen = ++this._gen;
    this._clearTimers();
    const sentence = this._sentences[sentenceIndexOf(this._sentences, from)];
    const end = speechChunkEnd(this._texts, from, sentence ? sentence.end : this._words.length);
    const { text, offsets } = buildUtterance(this._texts, from, end);
    const estimate = estimateTimings(this._texts.slice(from, end), this._rate, this._msPerUnit);
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = this._rate;
    if (this._voice) {
      utterance.voice = this._voice;
      utterance.lang = this._voice.lang;
    } else utterance.lang = this._lang();
    this._utterance = utterance;
    let startedAt = 0, heardBoundary = false;
    const stale = () => gen !== this._gen;
    const tick = () => {
      if (stale() || heardBoundary) return;
      const elapsed = now() - startedAt;
      let k = 0;
      while (k + 1 < estimate.length && estimate[k + 1].start <= elapsed) k++;
      this._setCurrent(from + k);
      if (k + 1 < estimate.length) this._later(tick, Math.max(16, estimate[k + 1].start - elapsed));
    };
    utterance.onstart = () => {
      if (stale()) return;
      this._spoken = true;
      startedAt = now();
      this._say("");
      tick();
    };
    utterance.onboundary = (e) => {
      if (stale() || e.name && e.name !== "word") return;
      if (!startedAt) utterance.onstart();
      heardBoundary = true;
      this._setCurrent(from + wordAtChar(offsets, e.charIndex || 0));
    };
    utterance.onend = () => {
      if (stale()) return;
      if (startedAt && !heardBoundary) {
        this._msPerUnit = calibrate(this._msPerUnit, estimate[estimate.length - 1].end, now() - startedAt);
      }
      if (end >= this._words.length) this._finish();
      else {
        this._setCurrent(end);
        this._speak(end);
      }
    };
    utterance.onerror = (e) => {
      if (stale() || e.error === "interrupted" || e.error === "canceled") return;
      const message = e.error === "not-allowed" ? MESSAGES.tapPlay : e.error === "network" ? MESSAGES.network : ["voice-unavailable", "synthesis-failed", "synthesis-unavailable", "language-unavailable", "text-too-long", "invalid-argument"].includes(e.error) ? MESSAGES.voiceFailed : ["audio-busy", "audio-hardware"].includes(e.error) ? MESSAGES.audioBusy : MESSAGES.stopped;
      this._stopWith(message);
    };
    let retried = false;
    const send = () => {
      if (stale()) return;
      synth.speak(utterance);
      this._later(() => {
        if (stale() || startedAt) return;
        if (!retried) {
          retried = true;
          synth.cancel();
          this._later(send, 80);
          return;
        }
        this._stopWith(this._voices.length ? MESSAGES.noStart : MESSAGES.noVoices);
      }, START_TIMEOUT_MS);
    };
    if (synth.speaking || synth.pending || synth.paused) {
      synth.cancel();
      if (this._spoken) this._later(send, 60);
      else send();
    } else send();
    if (this._voice && this._voice.localService === false && !/Android/i.test(navigator.userAgent)) {
      this._keepAlive = setInterval(() => {
        if (stale()) {
          clearInterval(this._keepAlive);
          return;
        }
        if (synth.speaking && !synth.paused) {
          synth.pause();
          synth.resume();
        }
      }, 1e4);
    }
  }
  _watchVoices() {
    const synth = typeof speechSynthesis !== "undefined" ? speechSynthesis : null;
    if (!synth) {
      if (!this._audio) this._say(MESSAGES.unsupported);
      return;
    }
    let tries = 0, timer = 0;
    const load = () => {
      const list = synth.getVoices() || [];
      if (!list.length) return false;
      this._voices = [...list];
      this._chooseVoice();
      if (this._statusText.textContent === MESSAGES.noVoices) this._say("");
      this._render();
      return true;
    };
    const poll = () => {
      if (load()) return;
      if (++tries < 12) timer = setTimeout(poll, 250);
      else if (!this._audio) this._say(MESSAGES.noVoices);
    };
    const changed = () => load();
    if (synth.addEventListener) synth.addEventListener("voiceschanged", changed);
    poll();
    this._unwatchVoices = () => {
      clearTimeout(timer);
      if (synth.removeEventListener) synth.removeEventListener("voiceschanged", changed);
    };
  }
  _lang() {
    return this.closest("[lang]")?.getAttribute("lang") || document.documentElement.lang || navigator.language || "en";
  }
  _chooseVoice() {
    this._voice = pickVoice(this._voices, this._lang(), this._voiceName);
  }
  _setVoice(name, fromUser) {
    this._voiceName = name;
    this._chooseVoice();
    if (fromUser) writePrefs({ voice: name });
    this._render();
    if (this._playing && !this._audio) this._speak(Math.max(this._index, 0));
  }
  _setRate(value, fromUser) {
    const rate = clampSpeed(value);
    this._rateSet = true;
    if (rate === this._rate) return;
    this._rate = rate;
    if (fromUser) writePrefs({ rate });
    this._render();
    if (this._audio) this._audio.playbackRate = rate;
    else if (this._playing) this._speak(Math.max(this._index, 0));
  }
  // Engine 2: your own audio file with word timings.
  _setupAudio() {
    if (this._playing) this.pause();
    this._halt();
    if (this._audio) {
      this._audio.removeAttribute("src");
      this._audio.load();
      this._audio = null;
    }
    this._timings = [];
    const config = this._audioConfig;
    if (config) {
      const audio = new Audio();
      audio.preload = "metadata";
      audio.src = config.src;
      audio.addEventListener("ended", () => {
        if (this._audio === audio && this._playing) this._finish();
      });
      audio.addEventListener("error", () => {
        if (this._audio !== audio) return;
        const code = audio.error ? audio.error.code : 0;
        this._stopWith(code === 4 || code === 3 ? MESSAGES.audioFormat : MESSAGES.audioLoad);
      });
      audio.addEventListener("timeupdate", () => {
        if (document.visibilityState !== "visible") this._audioTick();
      });
      this._audio = audio;
      this._timings = cleanTimings(config.words);
      if (this._statusText.textContent === MESSAGES.noVoices || this._statusText.textContent === MESSAGES.unsupported) this._say("");
    }
    this._checkTimings();
    this._render();
  }
  _checkTimings() {
    if (!this._audio || !this._words.length) return;
    if (this._timings.length !== this._words.length) this._say(MESSAGES.mismatch(this._timings.length, this._words.length));
    else if (this._statusText.textContent.startsWith("The audio has timings")) this._say("");
  }
  _syncAudioTime() {
    const audio = this._audio;
    if (!audio || this._index < 0) return;
    const timing = this._timings[Math.min(this._index, this._timings.length - 1)];
    if (!timing) return;
    if (indexAtTime(this._timings, audio.currentTime) !== this._index) {
      try {
        audio.currentTime = timing.start;
      } catch {
      }
    }
  }
  _playAudio() {
    const audio = this._audio;
    const gen = ++this._gen;
    this._clearTimers();
    if (!this._timings.length) {
      this._stopWith(MESSAGES.mismatch(0, this._words.length));
      return;
    }
    this._syncAudioTime();
    audio.playbackRate = this._rate;
    audio.preservesPitch = true;
    const loop = () => {
      if (gen !== this._gen) return;
      this._audioTick();
      this._raf = requestAnimationFrame(loop);
    };
    const started = audio.play();
    if (started && started.then) {
      started.then(() => {
        if (gen === this._gen) this._say(this._statusText.textContent.startsWith("The audio has timings") ? this._statusText.textContent : "");
      }).catch((error) => {
        if (gen !== this._gen) return;
        if (error && error.name === "AbortError") return;
        this._stopWith(error && error.name === "NotAllowedError" ? MESSAGES.tapPlay : error && error.name === "NotSupportedError" ? MESSAGES.audioFormat : MESSAGES.audioLoad);
      });
    }
    this._raf = requestAnimationFrame(loop);
  }
  _audioTick() {
    if (!this._playing || !this._audio) return;
    const k = Math.min(indexAtTime(this._timings, this._audio.currentTime), this._words.length - 1);
    if (k >= 0 && k !== this._index) this._setCurrent(k);
  }
  // ---- Input ----
  _onClick(e) {
    const path = e.composedPath();
    if (path.includes(this._dock)) return;
    const target = e.target instanceof Element ? e.target : null;
    if (!target || target.closest(INTERACTIVE)) return;
    const selection = typeof getSelection === "function" ? getSelection() : null;
    if (selection && !selection.isCollapsed && String(selection).trim()) return;
    const span = target.closest("[data-ra-w]");
    const index = span ? this._spanIndex.get(span) : void 0;
    if (index === void 0) return;
    this._userScrollUntil = 0;
    this.seek(index);
    this.play();
  }
  _onKey(e) {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    const path = e.composedPath();
    const inControls = path.includes(this._dock);
    if (e.key === "Escape" && this._openMenu) {
      e.preventDefault();
      this._closeMenu(true);
      return;
    }
    if (inControls) return;
    const origin = path[0];
    if (origin instanceof Element && origin !== this && origin.closest(INTERACTIVE)) return;
    if (e.key === " " || e.key === "k") {
      e.preventDefault();
      this.toggle();
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      this.back();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      this.forward();
    }
  }
  // ---- Rendering ----
  _say(message) {
    this._statusText.textContent = message || "";
    this._statusRow.hidden = !message;
  }
  _emit(name, detail) {
    this.dispatchEvent(new CustomEvent(name, { detail, bubbles: true, composed: true }));
  }
  _render() {
    const label = this._playing ? "Pause" : "Play";
    if (this._playBtn.getAttribute("aria-label") !== label) {
      this._playBtn.setAttribute("aria-label", label);
      this._playBtn.replaceChildren(icon(this._playing ? "pause" : "play"));
    }
    const empty = !this._words.length;
    for (const b of [this._playBtn, this._backBtn, this._fwdBtn]) b.setAttribute("aria-disabled", String(empty));
    this._speedLabel.textContent = formatSpeed(this._rate);
    this._speedMenu.button.setAttribute("aria-label", `Reading speed, ${this._rate} times`);
    this._voiceMenu.wrap.hidden = !!this._audio;
    const voiceName = this._voice ? shortVoiceName(this._voice.name) : "Voice";
    this._voiceLabel.textContent = voiceName;
    this._voiceMenu.button.setAttribute("aria-label", this._voice ? `Voice, ${this._voice.name}` : "Voice");
    this._renderProgress();
  }
  _renderProgress() {
    const n = this._words.length;
    const done = Math.max(this._index, 0);
    const fraction = n > 1 ? done / (n - 1) : 0;
    this._fill.style.transform = `scaleX(${fraction.toFixed(4)})`;
    this._thumb.style.left = `${(fraction * 100).toFixed(2)}%`;
    const remaining = n ? formatRemaining(n - done, this._rate) : "";
    this._remaining.textContent = remaining;
    this._slider.setAttribute("aria-valuemax", String(n));
    this._slider.setAttribute("aria-valuenow", String(n ? done + 1 : 0));
    this._slider.setAttribute("aria-valuetext", n ? `Word ${done + 1} of ${n}. ${remaining}.` : "No text");
  }
};
if (typeof customElements !== "undefined" && !customElements.get("read-along")) {
  customElements.define("read-along", ReadAlong);
}
export {
  MAX_CHUNK_CHARS,
  MS_PER_UNIT,
  ReadAlong,
  SPEEDS,
  STORAGE_PREFIX,
  WORDS_PER_MINUTE,
  buildUtterance,
  calibrate,
  clampSpeed,
  cleanTimings,
  estimateTimings,
  formatRemaining,
  formatSpeed,
  indexAtTime,
  lastAtOrBefore,
  nextSentenceStart,
  parsePosition,
  pickVoice,
  previousSentenceStart,
  rankVoices,
  resumeIndex,
  scoreVoice,
  sentenceIndexOf,
  serializePosition,
  shortVoiceName,
  shouldOfferResume,
  speechChunkEnd,
  splitParagraphs,
  splitSentences,
  storageName,
  tokenize,
  voicesForLanguage,
  wordAtChar,
  wordUnits
};
