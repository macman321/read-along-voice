// Regenerates tests/fixtures/words.json by running the real <read-along>
// splitting functions over a list of tricky strings. The Python port in
// src/read_along_voice/words.py is tested against this file.
//
//   node scripts/make_fixtures.mjs [path/to/read-along/src/core.js]
//
// By default it looks for the component checked out next to this project.
import { writeFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const corePath = resolve(process.argv[2] || resolve(here, '../../read-along/src/core.js'));
const { tokenize, splitSentences } = await import(pathToFileURL(corePath).href);

const cases = [
  '',
  '   ',
  'Hello world.',
  'Hello, world! How are you today?',
  'One.Two three',
  'It cost $5.50 on Jan. 3rd, 2024 — don\'t you think?',
  '“Well,” said Dr. Smith, ‘that\'s 50% off…’ (a state-of-the-art deal) at 3:30 p.m. & more!',
  'word—another and word — another and word–another and word -- another',
  'She paused——then spoke. —Yes. No—',
  'The U.S. is big. The U.S.A. is the same place. J. R. R. Tolkien wrote it. I. Am. Here.',
  'See No. 5 and no. it is not. e.g. this, i.e. that, vs. the other. Mr. and Mrs. Jones met Prof. Xu on St. James St. at 5 p.m. Then they left.',
  'Numbers: 1,000,000 and 3.14159 and 1/2 and 50% and #1 and 2nd and 1990s and 10:45 and -7 and +44 20 7946 0958.',
  'Money: $5, £10.50, €1,200, ¥500, 5¢ and $ 5 and USD 20.',
  'Quotes: "double" \'single\' “curly” ‘curly’ «guillemets» „low” and "nested \'inner\' quotes".',
  'Is it? Yes! No... Maybe…. Really?! "Stop!" he said. (Why?) [Because.] Then she left.',
  'Hyphens: well-known, mother-in-law, re-enter, co-op\'s, twenty-one, - alone, -- two, --- three, non- sense.',
  'Apostrophes: don\'t, can’t, I\'ll, she’d, rock \'n\' roll, \'tis, the dogs\' bowls, O\'Brien, ’90s.',
  'Symbols alone: & @ # % * + = / \\ | ~ ^ _ < > and ... and … and — and – and - and \' and " end.',
  'Email me at someone@example.com or visit https://example.com/a-b_c?d=1&e=2#top today.',
  'Tabs\tand\nnewlines\r\nand non-breaking em spaces​zero-width﻿bom.',
  'First paragraph ends here.\n\nSecond paragraph starts here.\n\n\nThird, after three newlines.',
  'ALL CAPS SENTENCE. another without capital. And One With Capitals.',
  'café naïve résumé Ångström façade São Paulo Zürich Łódź straße Ελληνικά Привет мир.',
  '日本語のテキスト。 中文 文本，没有空格。 한국어 텍스트 입니다.',
  'Emoji 😀 are 👍🏽 not words, but a1😀 is, and 😀b is. 𝐀. 𝐁old math. ① ② ③ ½ ² x² H₂O',
  'Ellipsis…and then. Wait...what? So . . . spaced. End',
  'A list: 1. First 2. Second 3) Third (4) Fourth a. b. c.',
  'Time 5 a.m. to 6 P.M. on Fri. the 3rd. approx. 20 kg. cf. vol. 2, fig. 3.',
  'He said, "I. am. serious." and left. "Are you?" she asked. \'Yes.\' he said.',
  'Dashes at ends— —start mid—dle end—. Em——double. ——lead.',
  'Trailing punctuation only !!! ??? ... --- ——— “” \'\' () []',
  'x', '—', '5', '.', 'a—', '—a', 'a—b', 'a——b—c—',
  'C++ and C# and .NET and node.js and v1.2.3-beta+build and 3D and R&D and AT&T and Q&A.',
  'Units: 5km 10°C 6\'2" 3×4 2+2=4 ~50 <10 >=20 100% 1e-9 0x1F.',
  'Mixed “quote—dash” and (paren—dash) and word,—dash and word.—Dash and word!—',
  'A very long sentence without any terminal punctuation that just keeps going and going, with commas, semicolons; colons: and (parentheses) but never actually ends',
  'Line one\nLine two\nLine three.\nLine four',
  'Chapter 1\n\nDown the Rabbit-Hole\n\nAlice was beginning to get very tired of sitting by her sister on the bank, and of having nothing to do: once or twice she had peeped into the book her sister was reading, but it had no pictures or conversations in it, “and what is the use of a book,” thought Alice “without pictures or conversations?”',
  'There was nothing so very remarkable in that; nor did Alice think it so very much out of the way to hear the Rabbit say to itself, “Oh dear! Oh dear! I shall be late!” (when she thought it over afterwards, it occurred to her that she ought to have wondered at this, but at the time it all seemed quite natural); but when the Rabbit actually took a watch out of its waistcoat-pocket, and looked at it, and then hurried on, Alice started to her feet.',
  'Arabic مرحبا بالعالم. Hebrew שלום עולם. Hindi नमस्ते दुनिया। Thai สวัสดีชาวโลก',
  'Roman numerals: Henry VIII, Louis XIV. Initials: J.K. Rowling, T. S. Eliot, e. e. cummings.',
  'Ph.D. M.D. B.Sc. a.k.a. etc. et al. Inc. Ltd. Co. Jr. Sr. Gen. Col. Capt. Lt. Sgt. Rev. Hon. Messrs. Mt. Everest.',
  '"\'(“Nested openers and closers.”)\'" Next.',
  'control\u0001chars\u001cand\u0085nel line para narrow math　ideographic ogham end',
  'soft­hyphen and combining é accent and zero‍joiner and ́lonecombining',
  '[link](http://x.y) and **bold** and _italic_ and `code` and <b>tag</b> and &amp; entity.',
];

// A seeded pseudo-random fuzz: strings built from characters that matter to the splitter.
function mulberry32(seed) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const rand = mulberry32(20260101);
const atoms = [
  'a', 'b', 'I', 'A', 'Z', 'no', 'No', 'Mr', 'dr', 'e.g', 'i.e', 'U.S', 'p.m', 'st', 'word', 'Word', '5', '42', '3rd',
  ' ', ' ', ' ', ' ', '  ', '\n', '\n\n', '\t', ' ', '.', '.', '.', ',', '!', '?', '…', ';', ':', '—', '—', '–', '-',
  "'", '"', '“', '”', '‘', '’', '«', '»', '(', ')', '[', ']', '$', '%', '&', '😀', 'é', 'ß', 'Σ', '中',
];
for (let n = 0; n < 400; n++) {
  const length = 1 + Math.floor(rand() * 30);
  let s = '';
  for (let k = 0; k < length; k++) s += atoms[Math.floor(rand() * atoms.length)];
  cases.push(s);
}

const out = cases.map(text => {
  const words = tokenize(text);
  return { text, words, sentences: splitSentences(text, words).map(s => [s.start, s.end]) };
});
const target = resolve(here, '../tests/fixtures/words.json');
writeFileSync(target, JSON.stringify({
  note: 'Made by scripts/make_fixtures.mjs from the <read-along> component\'s tokenize() and splitSentences(). Offsets are JavaScript (UTF-16) string indexes. Do not edit by hand.',
  cases: out,
}, null, 1) + '\n');
console.log(`${out.length} cases, ${out.reduce((n, c) => n + c.words.length, 0)} words -> ${target}`);
