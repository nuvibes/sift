import { readFile } from 'node:fs/promises';

import { againstKnown, looseGlobals } from './lib/anchored-globals.js';
import { everySvelteFile, fromSource, SOURCE } from './lib/tree.js';

const files = await everySvelteFile(SOURCE);
const sources = await Promise.all(
	files.map(async (file) => ({ file: fromSource(file), text: await readFile(file, 'utf8') }))
);
const { fresh: loose, stale } = againstKnown(looseGlobals(sources));

if (loose.length > 0) {
	console.error(
		"These rules are global and start with a class that is not this file's alone, so they reach\n" +
			'every screen in the application the moment this stylesheet loads, which happens when\n' +
			'somebody points at a link to it, not when they open it:\n'
	);
	for (const one of loose) {
		const whose =
			one.others.length > 0
				? `.${one.first} is also written by ${one.others.join(', ')}.`
				: `.${one.first} belongs to somebody else.`;
		console.error(`  ${one.file}\n    ${one.selector}\n    ${whose}`);
	}
	console.error(
		'\nAnchor it: start the rule at a class only this file writes, or wrap what it dresses in an\n' +
			"element of this file's own and write `.mine :global(.theirs)`."
	);
	process.exit(1);
}

if (stale.length > 0) {
	console.error(
		'These are listed as reaching other files and no longer do. Take them off the list:\n'
	);
	for (const one of stale) console.error(`  ${one}`);
	process.exit(1);
}

console.log(`anchored-globals: ${files.length} components checked; every global rule is bounded.`);
