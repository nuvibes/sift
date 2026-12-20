// Work's state is said in the decided words on every screen: the Badge's own and Up to date.
// A string whose first clause is a retired status word, once its count is taken off, is counted
// (`lib/status-words.js`, the lists in `tests/gates/data/vocabulary.json`). A ratchet held at zero.

import { readFile } from 'node:fs/promises';

import { copyIn } from './lib/copy.js';
import { retiredStatusIn } from './lib/status-words.js';
import { everyFile, fromSource, ratchet, SOURCE } from './lib/tree.js';

const SKIPPED = /\.test\.|\.d\.ts$|^routes\/design\//;

let count = 0;
let strings = 0;
const offenders = [];

for (const path of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	const where = fromSource(path);
	if (SKIPPED.test(where)) continue;
	for (const one of copyIn(await readFile(path, 'utf8'), where)) {
		if (one.kind === 'unreadable') continue;
		strings += 1;
		const found = retiredStatusIn(one.text, where);
		if (found === null) continue;
		count += 1;
		offenders.push(`${where}:${one.line}  "${one.text.trim()}" -> ${found.instead}`);
	}
}

// A reader that found nothing would hold the count at zero and pass forever.
if (strings < 3000) {
	console.error(`status words: read only ${strings} strings, which cannot be right.`);
	process.exit(1);
}

const complaint = await ratchet('status-words', 'retired', count, {
	what: 'status word(s) outside the decided list',
	instead:
		"Instead: the decided word, the Badge's own (`LABELS`), or a reason in its place\n" +
		'    ("Waiting for quiet hours"); status_words in tests/gates/data/vocabulary.json lists them.',
	offenders
});

if (complaint) {
	console.error(`\n  ${complaint}\n`);
	process.exit(1);
}

console.log(`Status words: ${count} retired status word(s) left on screen, of ${strings} strings.`);
