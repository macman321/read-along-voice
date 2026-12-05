// Prints, as JSON, the words the <read-along> component finds in a text.
// Used to double-check the server's word count against the real component.
//
//   node scripts/js_words.mjs file.txt [path/to/read-along/src/core.js]
import { readFileSync } from 'node:fs';
import { resolve, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const corePath = resolve(process.argv[3] || resolve(here, '../../read-along/src/core.js'));
const { tokenize } = await import(pathToFileURL(corePath).href);
const text = readFileSync(process.argv[2], 'utf8');
process.stdout.write(JSON.stringify(tokenize(text).map(w => w.text)));
