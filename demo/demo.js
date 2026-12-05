// Demo page for read-along-voice. Plain JavaScript, no build step.
import './read-along.js';

// ---- Which server to talk to -------------------------------------------------
// Normally this page is served by the voice server itself (http://127.0.0.1:8123/demo/),
// so the server is "here". If you open the page from another local web server, it
// looks for the voice server on the default port, or on ?server=http://127.0.0.1:PORT.
// Only addresses on this computer are accepted, so the page never talks to another host.
const LOCAL = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;
function serverAddress() {
  const asked = new URLSearchParams(location.search).get('server');
  if (asked && LOCAL.test(asked.replace(/\/$/, ''))) return asked.replace(/\/$/, '');
  if (location.pathname.startsWith('/demo')) return location.origin;
  return 'http://127.0.0.1:8123';
}
const SERVER = serverAddress();

// M4A is the smallest and plays almost everywhere. A few browsers (some Chromium
// builds on Linux) cannot play it, so they ask for MP3, and failing that WAV.
function pickFormat() {
  const probe = document.createElement('audio');
  if (probe.canPlayType('audio/mp4; codecs="mp4a.40.2"')) return 'm4a';
  if (probe.canPlayType('audio/mpeg')) return 'mp3';
  return 'wav';
}
const FORMAT = pickFormat();

const SAMPLE = [
  'Alice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do: once or twice she had peeped into the book her sister was reading, but it had no pictures or conversations in it, “and what is the use of a book,” thought Alice “without pictures or conversations?”',
  'So she was considering in her own mind (as well as she could, for the hot day made her feel very sleepy and stupid), whether the pleasure of making a daisy-chain would be worth the trouble of getting up and picking the daisies, when suddenly a White Rabbit with pink eyes ran close by her.',
].join('\n\n');

const $ = id => document.getElementById(id);
const el = {
  theme: $('theme'), status: $('status'), statusText: $('status-text'),
  notice: $('notice'), noticeText: $('notice-text'), noticeAction: $('notice-action'),
  text: $('text'), count: $('count'),
  voiceButton: $('voice-button'), voiceValue: $('voice-value'), voiceList: $('voice-list'),
  speed: $('speed'), tokenField: $('token-field'), token: $('token'),
  go: $('go'), goLabel: $('go-label'),
  result: $('result'), resultTitle: $('result-title'), stats: $('stats'), player: $('player'), resultNote: $('result-note'),
};
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');

const state = {
  ready: false,
  busy: false,
  maxChars: 20000,
  voices: [],
  voice: 'af_heart',
  speed: 1,
  active: -1, // highlighted option in the open voice list
};

// ---- Theme ------------------------------------------------------------------
const THEME_KEY = 'read-along-voice-demo:theme';
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  el.player.setAttribute('theme', theme);
  el.theme.setAttribute('aria-pressed', String(theme === 'dark'));
  el.theme.querySelector('span').textContent = theme === 'dark' ? 'Light' : 'Dark';
  el.theme.setAttribute('aria-label', theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme');
}
let savedTheme = null;
try { savedTheme = localStorage.getItem(THEME_KEY); } catch {}
applyTheme(savedTheme === 'dark' || savedTheme === 'light' ? savedTheme : matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
el.theme.addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  applyTheme(next);
  try { localStorage.setItem(THEME_KEY, next); } catch {}
});

// ---- Messages ---------------------------------------------------------------
function showNotice(message, action) {
  el.noticeText.textContent = message;
  el.noticeAction.hidden = !action;
  if (action) {
    el.noticeAction.textContent = action.label;
    el.noticeAction.onclick = action.run;
  }
  el.notice.hidden = false;
}
function hideNotice() {
  el.notice.hidden = true;
  el.noticeText.textContent = '';
}
function setStatus(kind, message) {
  el.status.dataset.state = kind;
  el.statusText.textContent = message;
}

const NOT_RUNNING = 'The voice server is not running. Start it with ./run.sh in the read-along-voice folder, then press “Check again”.';

/** Turn any failure into a sentence that says what to do. */
async function explain(response) {
  let data = null;
  try { data = await response.json(); } catch {}
  if (response.status === 401) {
    el.tokenField.hidden = false;
    return 'This server needs its API token. Paste the api_token from config.toml into the “API token” box, then press Speak.';
  }
  if (data && typeof data.message === 'string') return data.message;
  return `The voice server answered with an error (${response.status}). Look at the terminal where ./run.sh is running for details.`;
}

function headers(json) {
  const out = json ? { 'Content-Type': 'application/json' } : {};
  if (el.token.value.trim()) out.Authorization = `Bearer ${el.token.value.trim()}`;
  return out;
}

// ---- Server status and voices -----------------------------------------------
let retryTimer = 0;
async function checkServer() {
  clearTimeout(retryTimer);
  if (!state.ready) setStatus('checking', 'Looking for the voice server…');
  try {
    const response = await fetch(`${SERVER}/health`, { cache: 'no-store' });
    if (!response.ok) throw new Error('unhealthy');
    const health = await response.json();
    state.maxChars = health.max_text_chars || state.maxChars;
    el.tokenField.hidden = !health.auth_required;
    const wasDown = !state.ready;
    state.ready = true;
    setStatus('ready', `Voice server ready · ${SERVER.replace(/^https?:\/\//, '')} · Kokoro, running on this computer`);
    if (wasDown && el.noticeText.textContent === NOT_RUNNING) hideNotice();
    if (!state.voices.length) loadVoices();
  } catch {
    state.ready = false;
    setStatus('down', 'Voice server not found');
    showNotice(NOT_RUNNING, { label: 'Check again', run: checkServer });
    retryTimer = setTimeout(checkServer, 5000); // keep looking quietly
  }
  updateCount();
}

async function loadVoices() {
  try {
    const response = await fetch(`${SERVER}/voices`, { headers: headers(false) });
    if (!response.ok) return; // with a token set, the list loads after the token is typed
    const data = await response.json();
    state.voices = data.voices;
    if (!state.voices.some(v => v.id === state.voice)) state.voice = data.default;
    let saved = null;
    try { saved = localStorage.getItem('read-along-voice-demo:voice'); } catch {}
    if (saved && state.voices.some(v => v.id === saved)) state.voice = saved;
    else state.voice = data.default;
    renderVoices();
  } catch { /* checkServer reports a server that is down */ }
}
el.token.addEventListener('change', () => { if (!state.voices.length) loadVoices(); });

// ---- Voice picker (a listbox; no native <select>) ----------------------------
const GROUPS = [
  ['American English', v => v.lang === 'en-US'],
  ['British English', v => v.lang === 'en-GB'],
  ['Other languages (highlight is estimated)', v => !v.lang.startsWith('en')],
];
const TICK = '<svg class="tick" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>';

function voiceLabel(v) {
  return v ? `${v.name} · ${v.language}` : state.voice;
}
function renderVoices() {
  const current = state.voices.find(v => v.id === state.voice);
  if (current) {
    el.voiceValue.replaceChildren(
      Object.assign(document.createElement('b'), { textContent: current.name }), ' ',
      Object.assign(document.createElement('small'), { textContent: current.language }),
    );
  }
  el.voiceList.replaceChildren();
  for (const [title, test] of GROUPS) {
    const voices = state.voices.filter(test);
    if (!voices.length) continue;
    const heading = Object.assign(document.createElement('div'), { className: 'group', textContent: title });
    heading.setAttribute('role', 'presentation');
    el.voiceList.append(heading);
    for (const v of voices) {
      const option = document.createElement('div');
      option.className = 'option';
      option.id = `voice-${v.id}`;
      option.dataset.voice = v.id;
      option.setAttribute('role', 'option');
      option.setAttribute('aria-selected', String(v.id === state.voice));
      option.innerHTML = TICK;
      const meta = [v.gender === 'female' ? 'Female' : 'Male'];
      if (!v.lang.startsWith('en')) meta.push(v.language);
      if (v.installed === false) meta.push('downloads on first use');
      option.append(
        Object.assign(document.createElement('span'), { className: 'name', textContent: v.name }),
        Object.assign(document.createElement('span'), { className: 'meta', textContent: meta.join(' · ') }),
      );
      el.voiceList.append(option);
    }
  }
}
function options() { return [...el.voiceList.querySelectorAll('.option')]; }
function setActive(index) {
  const all = options();
  if (!all.length) return;
  state.active = Math.min(Math.max(index, 0), all.length - 1);
  all.forEach((o, k) => o.classList.toggle('active', k === state.active));
  el.voiceList.setAttribute('aria-activedescendant', all[state.active].id);
  all[state.active].scrollIntoView({ block: 'nearest' });
}
function openVoices() {
  if (!state.voices.length) {
    showNotice(state.ready ? 'The voice list could not be loaded. If the server has a token, paste it into the “API token” box first.' : NOT_RUNNING,
      state.ready ? null : { label: 'Check again', run: checkServer });
    return;
  }
  el.voiceList.hidden = false;
  el.voiceButton.setAttribute('aria-expanded', 'true');
  setActive(Math.max(0, options().findIndex(o => o.dataset.voice === state.voice)));
  el.voiceList.focus({ preventScroll: true });
}
function closeVoices(focusButton = true) {
  if (el.voiceList.hidden) return;
  el.voiceList.hidden = true;
  el.voiceButton.setAttribute('aria-expanded', 'false');
  if (focusButton) el.voiceButton.focus({ preventScroll: true });
}
function chooseVoice(id) {
  state.voice = id;
  try { localStorage.setItem('read-along-voice-demo:voice', id); } catch {}
  renderVoices();
  closeVoices();
}
el.voiceButton.addEventListener('click', () => (el.voiceList.hidden ? openVoices() : closeVoices()));
el.voiceButton.addEventListener('keydown', e => {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); openVoices(); }
});
el.voiceList.addEventListener('click', e => {
  const option = e.target.closest('.option');
  if (option) chooseVoice(option.dataset.voice);
});
el.voiceList.addEventListener('pointermove', e => {
  const option = e.target.closest('.option');
  if (option) setActive(options().indexOf(option));
});
let typed = '', typedAt = 0;
el.voiceList.addEventListener('keydown', e => {
  const all = options();
  if (e.key === 'ArrowDown') { e.preventDefault(); setActive(state.active + 1); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(state.active - 1); }
  else if (e.key === 'Home') { e.preventDefault(); setActive(0); }
  else if (e.key === 'End') { e.preventDefault(); setActive(all.length - 1); }
  else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (all[state.active]) chooseVoice(all[state.active].dataset.voice); }
  else if (e.key === 'Escape') { e.preventDefault(); closeVoices(); }
  else if (e.key === 'Tab') closeVoices(false);
  else if (e.key.length === 1) { // type a name to jump to it
    const now = Date.now();
    typed = now - typedAt > 700 ? e.key : typed + e.key;
    typedAt = now;
    const hit = all.findIndex(o => o.querySelector('.name').textContent.toLowerCase().startsWith(typed.toLowerCase()));
    if (hit >= 0) setActive(hit);
  }
});
document.addEventListener('pointerdown', e => {
  if (!el.voiceList.hidden && !e.target.closest('.voice-wrap')) closeVoices(false);
});

// ---- Speed (a radio group of buttons) -----------------------------------------
function setSpeed(value, focus) {
  state.speed = value;
  for (const b of el.speed.querySelectorAll('button')) {
    const on = Number(b.dataset.speed) === value;
    b.setAttribute('aria-checked', String(on));
    b.tabIndex = on ? 0 : -1;
    if (on && focus) b.focus();
  }
}
el.speed.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (b) setSpeed(Number(b.dataset.speed), false);
});
el.speed.addEventListener('keydown', e => {
  const buttons = [...el.speed.querySelectorAll('button')];
  const at = buttons.findIndex(b => b.getAttribute('aria-checked') === 'true');
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  setSpeed(Number(buttons[(at + step + buttons.length) % buttons.length].dataset.speed), true);
});

// ---- Text ---------------------------------------------------------------------
const number = new Intl.NumberFormat('en');
function updateCount() {
  const length = [...el.text.value].length;
  const over = length > state.maxChars;
  el.count.dataset.over = String(over);
  el.count.textContent = over
    ? `${number.format(length)} of ${number.format(state.maxChars)} characters. Shorten the text by ${number.format(length - state.maxChars)} characters, or raise max_text_chars in config.toml.`
    : `${number.format(length)} of ${number.format(state.maxChars)} characters`;
  el.go.setAttribute('aria-disabled', String(state.busy || over || !el.text.value.trim()));
}
el.text.value = SAMPLE;
el.text.addEventListener('input', updateCount);

// ---- Speak --------------------------------------------------------------------
function duration(seconds) {
  const s = Math.round(seconds);
  return s < 60 ? `${s} seconds` : `${Math.floor(s / 60)} min ${s % 60} s`;
}
/** Numbers count up to their value rather than jumping (off with reduced motion). */
function countUp(node, to, format) {
  if (reducedMotion.matches || !(to > 0)) { node.textContent = format(to); return; }
  const start = performance.now();
  const tick = now => {
    const t = Math.min((now - start) / 450, 1);
    node.textContent = format(to * (1 - Math.pow(1 - t, 3)));
    if (t < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
function stat(value, format, label) {
  const item = document.createElement('li');
  const strong = document.createElement('b');
  item.append(strong, ` ${label}`);
  if (typeof value === 'number') countUp(strong, value, format); else strong.textContent = value;
  return item;
}

function setBusy(busy) {
  state.busy = busy;
  el.go.dataset.busy = String(busy);
  el.goLabel.textContent = busy ? 'Making speech…' : 'Speak';
  updateCount();
}

async function speak() {
  if (state.busy) return;
  const text = el.text.value;
  if (!text.trim()) { showNotice('There is no text yet. Type or paste something into the box, then press Speak.'); el.text.focus(); return; }
  if ([...text].length > state.maxChars) { showNotice(el.count.textContent); return; }
  hideNotice();
  closeVoices(false);
  el.player.pause();
  setBusy(true);
  const started = performance.now();
  try {
    let response;
    try {
      response = await fetch(`${SERVER}/speak`, {
        method: 'POST',
        headers: headers(true),
        body: JSON.stringify({ text, voice: state.voice, speed: state.speed, format: FORMAT }),
      });
    } catch {
      state.ready = false;
      setStatus('down', 'Voice server not found');
      showNotice(NOT_RUNNING, { label: 'Check again', run: checkServer });
      return;
    }
    if (!response.ok) { showNotice(await explain(response)); return; }
    const answer = await response.json();
    const took = (performance.now() - started) / 1000;

    // Hand the text and the audio to the element.
    el.player.audio = null;
    el.player.text = text;
    el.result.hidden = false;
    await new Promise(requestAnimationFrame);
    el.player.audio = { src: answer.audio_url, words: answer.words };

    const voice = state.voices.find(v => v.id === answer.voice);
    el.stats.replaceChildren(
      stat(answer.word_count, n => number.format(Math.round(n)), 'words'),
      stat(duration(answer.duration), null, 'of speech'),
      stat(answer.cached ? 'Instant' : took, n => `${n.toFixed(1)} s`, answer.cached ? '(already made, from the cache)' : 'to make'),
      stat(voice ? voice.name : answer.voice, null, voice ? voice.language : 'voice'),
    );
    const notes = [];
    if (answer.timings !== 'model') notes.push(answer.timings_note || 'The word times are estimated, so the highlight is only roughly in step.');
    if (el.player.wordCount !== answer.words.length) {
      notes.push(`The server timed ${answer.words.length} words but the page found ${el.player.wordCount}. Please report this text as a bug; the highlight may drift.`);
    }
    el.resultNote.textContent = notes.length ? notes.join(' ') : 'Tap any word to jump there. The bar at the bottom has play, pause and sentence skipping.';

    el.result.classList.remove('enter');
    void el.result.offsetWidth; // restart the entry animation
    el.result.classList.add('enter');
    el.result.scrollIntoView({ behavior: reducedMotion.matches ? 'auto' : 'smooth', block: 'start' });
    el.resultTitle.focus({ preventScroll: true });
    el.player.play(); // if the browser wants a tap first, the element says so itself
  } finally {
    setBusy(false);
  }
}
el.go.addEventListener('click', speak);
el.text.addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); speak(); }
});

const snippet = $('snippet-server');
if (snippet) snippet.textContent = SERVER;
updateCount();
checkServer();
