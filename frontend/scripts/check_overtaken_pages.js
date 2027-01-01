import { readFile } from 'node:fs/promises';

import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const METHOD = /^\t(?:async )?(#?\w+)(?:<[^>\n]*>)?\([\s\S]*?^\t\}$/gm;
const HOLDS = /\bthis\.items\s*=(?!=)/;

const offenders = [];
let stores = 0;

for (const path of await everyFile(SOURCE, ['.svelte.ts'])) {
	const text = withoutComments(await readFile(path, 'utf8'));
	if (!/= new Reads\(\)/.test(text)) continue;
	stores += 1;
	for (const method of text.matchAll(METHOD)) {
		const [body, name] = method;
		if (!HOLDS.test(body) || name === 'forget') continue;
		if (/\bthis\.#reads\.(?:wrote|begin)\(\)/.test(body)) continue;
		const line = text.slice(0, method.index).split('\n').length;
		offenders.push(`${fromSource(path)}:${line}  ${name}`);
	}
}

if (stores === 0) {
	console.error(
		'overtaken-pages: found no store that numbers its reads. That is too few to be right.'
	);
	process.exit(1);
}

if (offenders.length > 0) {
	console.error(
		`\n${offenders.length} method(s) change a list and do not say so.\n\n` +
			'  A page asked for before the change is still on its way, and draws the old rows over it.\n' +
			'  Call `this.#reads.wrote()` beside the change, and that page is asked for again.\n'
	);
	for (const one of offenders) console.error(`    ${one}`);
	process.exit(1);
}

console.log(`overtaken-pages: every change to a list is told to its reads, in ${stores} files.`);
