// Drives the demo page in a headless browser against a running server and checks that
// the highlight keeps step with the audio. Also takes the screenshots in docs/.
//
//   ./run.sh --port 8124            (in another terminal)
//   node scripts/check_demo.mjs http://127.0.0.1:8124
//
// Needs Playwright (npm i playwright && npx playwright install chromium) somewhere Node
// can find it: run this from a folder that has it in node_modules, or set PLAYWRIGHT_FROM
// to such a folder.
import { createRequire } from 'node:module';
import { readFileSync, mkdirSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(resolve(process.env.PLAYWRIGHT_FROM || process.cwd(), 'noop.js'));
const { chromium } = require('playwright');

const server = (process.argv[2] || 'http://127.0.0.1:8123').replace(/\/$/, '');
const docs = resolve(here, '../docs');
mkdirSync(docs, { recursive: true });
const fixtures = JSON.parse(readFileSync(resolve(here, '../tests/fixtures/words.json'), 'utf8')).cases;

let failures = 0;
const check = (ok, label, detail = '') => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${detail ? `  (${detail})` : ''}`);
  if (!ok) failures++;
};

async function open(browser, { width, height, scheme, url = `${server}/demo/`, reducedMotion = 'no-preference' }) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme: scheme, reducedMotion, deviceScaleFactor: 2 });
  const page = await context.newPage();
  const log = { errors: [], requests: [] };
  page.on('console', m => { if (m.type() === 'error') log.errors.push(m.text()); });
  page.on('pageerror', e => log.errors.push(String(e)));
  page.on('request', r => log.requests.push(r.url()));
  page.on('dialog', d => { log.errors.push(`browser dialog: ${d.message()}`); d.dismiss(); });
  await page.goto(url);
  return { context, page, log };
}

/** Press Speak, then watch the audio clock and the highlighted word together. */
async function speakAndWatch(page, seconds = 6) {
  const answered = page.waitForResponse(r => r.url().endsWith('/speak') && r.request().method() === 'POST');
  await page.click('#go');
  const answer = await (await answered).json();
  await page.waitForFunction(() => document.getElementById('player').playing === true, null, { timeout: 15000 });
  const samples = [];
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    samples.push(await page.evaluate(() => {
      const p = document.getElementById('player');
      return { t: p._audio ? p._audio.currentTime : -1, i: p.index, playing: p.playing };
    }));
    await page.waitForTimeout(100);
  }
  const expected = t => { let k = -1; for (let n = 0; n < answer.words.length; n++) { if (answer.words[n].start <= t) k = n; else break; } return k; };
  const usable = samples.filter(s => s.t > 0);
  const exact = usable.filter(s => s.i === expected(s.t)).length;
  const near = usable.filter(s => Math.abs(s.i - expected(s.t)) <= 1).length;
  return { answer, samples: usable, exact, near, first: usable[0], last: usable[usable.length - 1] };
}

const browser = await chromium.launch();

// ---- 1. The component in a real browser finds the same words as the fixtures ----
{
  const { context, page, log } = await open(browser, { width: 1180, height: 820, scheme: 'light' });
  await page.waitForFunction(() => customElements.get('read-along'));
  const result = await page.evaluate(cases => {
    const el = document.createElement('read-along');
    el.style.display = 'none';
    document.body.append(el);
    const wrong = [];
    for (const c of cases) {
      el.text = c.text;
      if (el.wordCount !== c.words.length) wrong.push([c.text, el.wordCount, c.words.length]);
    }
    el.remove();
    return wrong;
  }, fixtures);
  check(result.length === 0, `component in the browser finds the fixture word counts for all ${fixtures.length} texts`, result.slice(0, 3).map(r => JSON.stringify(r)).join(' '));
  await context.close();
  void log;
}

// ---- 2. Desktop, light: speak, watch the highlight, screenshot ----
{
  const { context, page, log } = await open(browser, { width: 1180, height: 820, scheme: 'light' });
  await page.waitForSelector('#status[data-state="ready"]');
  await page.waitForFunction(() => document.querySelectorAll('#voice-list .option').length > 10);
  await page.waitForTimeout(700);
  await page.screenshot({ path: resolve(docs, 'demo-desktop-light-start.png') });

  const format = await page.evaluate(() => document.createElement('audio').canPlayType('audio/mp4; codecs="mp4a.40.2"') ? 'm4a' : 'mp3');
  const watch = await speakAndWatch(page, 7);
  const { answer } = watch;
  const pageCount = await page.evaluate(() => document.getElementById('player').wordCount);
  check(answer.words.length === pageCount, 'server word count equals the element\'s word count', `${answer.words.length} vs ${pageCount}, format ${answer.format} (browser picked ${format})`);
  check(watch.samples.length >= 40, 'audio is playing and currentTime is readable', `${watch.samples.length} samples`);
  check(watch.last.t - watch.first.t > 5, 'audio.currentTime advances', `${watch.first.t.toFixed(2)} s -> ${watch.last.t.toFixed(2)} s`);
  check(watch.last.i > watch.first.i + 8, 'the highlighted word advances', `word ${watch.first.i} -> word ${watch.last.i}`);
  check(watch.near === watch.samples.length, 'highlight is the word at audio.currentTime (within one word) in every sample',
    `${watch.exact}/${watch.samples.length} exact, ${watch.near}/${watch.samples.length} within one word`);
  const highlighted = await page.evaluate(() => {
    const p = document.getElementById('player');
    const now = p.querySelector('.ra-now');
    return now ? now.textContent : null;
  });
  check(Boolean(highlighted), 'a word carries the highlight class', `"${highlighted}"`);
  await page.screenshot({ path: resolve(docs, 'demo-desktop-light.png') });

  // Tap a word: the audio jumps there.
  await page.evaluate(() => document.getElementById('player').seek(40));
  await page.waitForTimeout(600);
  const after = await page.evaluate(() => ({ t: document.getElementById('player')._audio.currentTime, i: document.getElementById('player').index }));
  check(Math.abs(after.t - answer.words[40].start) < 1.2 && after.i >= 40 && after.i <= 43, 'seeking to word 40 moves the audio to its start time', `t=${after.t.toFixed(2)} s, word 40 starts at ${answer.words[40].start} s`);
  await page.evaluate(() => document.getElementById('player').pause());

  // Same text again: served from the cache.
  const again = page.waitForResponse(r => r.url().endsWith('/speak'));
  await page.click('#go');
  check((await (await again).json()).cached === true, 'the same request again comes from the cache');
  await page.waitForTimeout(300);
  await page.evaluate(() => document.getElementById('player').pause());

  const hosts = [...new Set(log.requests.map(u => (u.startsWith('data:') || u.startsWith('blob:')) ? 'inline' : new URL(u).host))];
  check(hosts.every(h => h === 'inline' || h === new URL(server).host), 'no requests to other hosts', hosts.join(', '));
  check(log.errors.length === 0, 'no console errors or browser dialogs', log.errors.join(' | '));

  const natives = await page.evaluate(() => ({
    selects: document.querySelectorAll('select').length,
    audioControls: document.querySelectorAll('audio[controls]').length,
    small: [...document.querySelectorAll('button, [role="option"], input, textarea')]
      .filter(e => e.offsetParent !== null)
      .map(e => ({ id: e.id || e.textContent.trim().slice(0, 20), h: Math.round(e.getBoundingClientRect().height), w: Math.round(e.getBoundingClientRect().width) }))
      .filter(b => b.h < 44 || b.w < 44),
  }));
  check(natives.selects === 0 && natives.audioControls === 0, 'no native <select> or <audio controls>');
  check(natives.small.length === 0, 'every visible control is at least 44 px', JSON.stringify(natives.small));
  await context.close();
}

// ---- 3. Desktop dark, phone light, phone dark ----
for (const [name, width, height, scheme] of [
  ['demo-desktop-dark', 1180, 820, 'dark'],
  ['demo-phone-light', 390, 844, 'light'],
  ['demo-phone-dark', 390, 844, 'dark'],
]) {
  const { context, page, log } = await open(browser, { width, height, scheme });
  await page.waitForSelector('#status[data-state="ready"]');
  await page.waitForFunction(() => document.querySelectorAll('#voice-list .option').length > 10);
  if (width < 600) {
    await page.waitForTimeout(700);
    await page.screenshot({ path: resolve(docs, `${name}-start.png`) });
    if (scheme === 'light') {
      await page.click('#voice-button');
      await page.waitForTimeout(300);
      await page.screenshot({ path: resolve(docs, 'demo-phone-voices.png') });
      const small = await page.evaluate(() => [...document.querySelectorAll('#voice-list .option')].filter(o => o.getBoundingClientRect().height < 44).length);
      check(small === 0, 'voice options are at least 44 px tall on a phone');
      await page.keyboard.press('Escape');
    }
  }
  const watch = await speakAndWatch(page, 4);
  check(watch.near === watch.samples.length && watch.last.i > watch.first.i, `${name}: highlight follows the audio`, `${watch.exact}/${watch.samples.length} exact`);
  await page.screenshot({ path: resolve(docs, `${name}.png`) });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  check(overflow <= 0, `${name}: no sideways scrolling`, `${overflow} px`);
  check(log.errors.length === 0, `${name}: no console errors`, log.errors.join(' | '));
  await page.evaluate(() => document.getElementById('player').pause());
  await context.close();
}

// ---- 4. Server not running: the page says how to fix it ----
{
  const { context, page } = await open(browser, { width: 390, height: 844, scheme: 'light', url: `${server}/demo/?server=http://127.0.0.1:9` });
  await page.waitForSelector('#notice:not([hidden])');
  const message = await page.textContent('#notice-text');
  check(message.includes('The voice server is not running. Start it with ./run.sh'), 'a stopped server is explained with the fix', message);
  await page.waitForTimeout(600);
  await page.screenshot({ path: resolve(docs, 'demo-phone-error.png') });
  await context.close();
}

// ---- 5. Reduced motion: nothing animates ----
{
  const { context, page } = await open(browser, { width: 1180, height: 820, scheme: 'light', reducedMotion: 'reduce' });
  await page.waitForSelector('#status[data-state="ready"]');
  const running = await page.evaluate(() => document.getAnimations().filter(a => a.playState === 'running').length);
  check(running === 0, 'with "reduce motion" on, no animation runs', `${running} running`);
  await context.close();
}

await browser.close();

// ---- 6. Real Google Chrome, if installed: plays the default M4A ----
try {
  const chrome = await chromium.launch({ channel: 'chrome' });
  const { context, page, log } = await open(chrome, { width: 1180, height: 820, scheme: 'light' });
  await page.waitForSelector('#status[data-state="ready"]');
  await page.waitForFunction(() => document.querySelectorAll('#voice-list .option').length > 10);
  const watch = await speakAndWatch(page, 5);
  check(watch.answer.format === 'm4a', 'Google Chrome asks for M4A', watch.answer.format);
  check(watch.near === watch.samples.length && watch.last.i > watch.first.i + 5, 'Google Chrome: highlight follows the M4A audio',
    `${watch.exact}/${watch.samples.length} exact, word ${watch.first.i} -> ${watch.last.i}`);
  check(log.errors.length === 0, 'Google Chrome: no console errors', log.errors.join(' | '));
  await chrome.close();
} catch (error) {
  console.log(`skip Google Chrome check: ${String(error).split('\n')[0]}`);
}

console.log(failures ? `\n${failures} check(s) failed` : '\nall checks passed');
process.exit(failures ? 1 : 0);
