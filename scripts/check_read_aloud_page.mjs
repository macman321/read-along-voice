// Opens a page made by the read-aloud skill (read-aloud.sh say <file> --page) straight from disk in a
// headless browser and checks that it plays, that the highlight keeps step with the audio, and that
// it asks for nothing outside its own folder.
//
//   node scripts/check_read_aloud_page.mjs path/to/name.html [folder for screenshots]
//
// Needs Playwright somewhere Node can find it: run this from a folder that has it in node_modules,
// or set PLAYWRIGHT_FROM to such a folder.
import { createRequire } from 'node:module';
import { readFileSync, mkdirSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { pathToFileURL } from 'node:url';

const require = createRequire(resolve(process.env.PLAYWRIGHT_FROM || process.cwd(), 'noop.js'));
const { chromium } = require('playwright');

if (!process.argv[2]) {
  console.error('Which page? Usage: node scripts/check_read_aloud_page.mjs path/to/name.html [folder for screenshots]');
  process.exit(2);
}
const file = resolve(process.argv[2]);
const shots = process.argv[3] ? resolve(process.argv[3]) : null;
if (shots) mkdirSync(shots, { recursive: true });
const folder = pathToFileURL(dirname(file)).href + '/';
const data = JSON.parse(readFileSync(file.replace(/\.html$/, '.json'), 'utf8'));

let failures = 0;
const check = (ok, label, detail = '') => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${detail ? `  (${detail})` : ''}`);
  if (!ok) failures++;
};

const browser = await chromium.launch();
async function open({ width, height, scheme }) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme: scheme, deviceScaleFactor: 2 });
  const page = await context.newPage();
  const log = { errors: [], requests: [] };
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') log.errors.push(m.text()); });
  page.on('pageerror', e => log.errors.push(String(e)));
  page.on('request', r => log.requests.push(r.url()));
  page.on('dialog', d => { log.errors.push(`browser dialog: ${d.message()}`); d.dismiss(); });
  await page.goto(pathToFileURL(file).href);
  await page.waitForFunction(() => document.getElementById('reader')?.wordCount > 0, null, { timeout: 10000 });
  return { context, page, log };
}

{
  const { context, page, log } = await open({ width: 1180, height: 820, scheme: 'light' });
  const count = await page.evaluate(() => document.getElementById('reader').wordCount);
  check(count === data.words.length, 'the page finds as many words as there are timings', `${count} vs ${data.words.length}`);

  // Start the way a person does: tap the first word.
  await page.locator('#reader [data-ra-w]').first().click();
  await page.waitForFunction(() => document.getElementById('reader').playing === true, null, { timeout: 10000 });
  const samples = [];
  const until = Date.now() + 6000;
  while (Date.now() < until) {
    samples.push(await page.evaluate(() => {
      const el = document.getElementById('reader');
      return { t: el._audio ? el._audio.currentTime : -1, i: el.index, now: el.querySelector('.ra-now')?.textContent ?? null };
    }));
    await page.waitForTimeout(100);
  }
  const expected = t => { let k = -1; for (let n = 0; n < data.words.length; n++) { if (data.words[n].start <= t) k = n; else break; } return k; };
  const usable = samples.filter(s => s.t > 0);
  const first = usable[0], last = usable[usable.length - 1];
  check(usable.length >= 30, 'the audio is playing', `${usable.length} samples`);
  check(last && last.t - first.t > 4, 'the audio clock advances', last ? `${first.t.toFixed(2)} s -> ${last.t.toFixed(2)} s` : '');
  check(last && last.i > first.i + 5, 'the highlighted word advances', last ? `word ${first.i} -> word ${last.i}` : '');
  const near = usable.filter(s => Math.abs(s.i - expected(s.t)) <= 1).length;
  check(near === usable.length, 'the highlight is the word being spoken (within one word) in every sample', `${near}/${usable.length}`);
  check(usable.every(s => s.now && s.now.trim() === data.words[s.i]?.text), 'the highlighted text is that word', `last: "${last?.now}"`);
  if (shots) await page.screenshot({ path: resolve(shots, 'page-desktop-light.png') });

  const small = await page.evaluate(() => {
    const bar = document.getElementById('reader').shadowRoot;
    return [...(bar ? bar.querySelectorAll('button, [role="button"], input, select') : [])]
      .filter(e => e.getClientRects().length)
      .map(e => { const r = e.getBoundingClientRect(); return { tag: e.tagName, label: e.getAttribute('aria-label'), w: Math.round(r.width), h: Math.round(r.height) }; })
      .filter(r => r.w < 44 || r.h < 44);
  });
  check(small.length === 0, 'every control is at least 44 px', JSON.stringify(small).slice(0, 200));
  check(log.errors.length === 0, 'no console errors or warnings, no browser dialogs', log.errors.slice(0, 3).join(' | '));
  const outside = log.requests.filter(u => !u.startsWith(folder));
  check(outside.length === 0, 'no request outside the page\'s own folder', `${log.requests.length} requests: ${[...new Set(log.requests.map(u => u.startsWith(folder) ? u.slice(folder.length) : u))].join(', ')}`);
  await context.close();
}

for (const [name, width, height, scheme] of [['tablet-portrait-dark', 820, 1180, 'dark'], ['phone-dark', 390, 844, 'dark'], ['phone-light', 390, 844, 'light']]) {
  const { context, page, log } = await open({ width, height, scheme });
  await page.locator('#reader [data-ra-w]').nth(12).click();
  await page.waitForFunction(() => document.getElementById('reader').playing === true, null, { timeout: 10000 });
  await page.waitForTimeout(1200);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  check(!wide && log.errors.length === 0, `${name} (${width}x${height}): plays, nothing wider than the screen, no errors`, log.errors.slice(0, 2).join(' | '));
  if (shots) await page.screenshot({ path: resolve(shots, `page-${name}.png`) });
  await context.close();
}

await browser.close();
console.log(failures ? `\n${failures} check(s) failed.` : '\nAll checks passed.');
process.exit(failures ? 1 : 0);
