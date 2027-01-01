import { readFile } from 'node:fs/promises';

import { unscopedEmptiesIn } from './lib/empty-scope.js';
import { everySvelteFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const A_HARNESS = /\.test\.svelte$/;

const offenders = [];

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (A_HARNESS.test(where)) continue;
	for (const { line, what } of unscopedEmptiesIn(withoutComments(await readFile(path, 'utf8')))) {
		offenders.push(`${where}:${line}  ${what}`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} empty state(s) that do not say their scope:\n    ` +
			offenders.join('\n    ') +
			'\n  Instead: scope="page" where the empty thing is the screen (glyph, display line,' +
			' sentence, the one action), scope="block" where it sits inside a page (the sentence alone).\n'
	);
	process.exit(1);
}

console.log('Empty scope: every empty state says whether it is a page or a block.');
