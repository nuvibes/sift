import { readFile } from 'node:fs/promises';

import { stepFaultsIn } from './lib/first-few.js';
import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const NOT_A_SCREEN = /\.(test|spec)\.(ts|js)$|\.test\.svelte$/;

const offenders = [];

for (const path of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	const where = fromSource(path);
	if (NOT_A_SCREEN.test(where)) continue;
	for (const { line, what, instead } of stepFaultsIn(
		withoutComments(await readFile(path, 'utf8')),
		where
	)) {
		offenders.push(`${where}:${line}  ${what}. Instead: ${instead}.`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} list(s) not opening in the shared steps:\n    ` +
			offenders.join('\n    ') +
			'\n  A press that leads elsewhere or filters is named in scripts/lib/first-few.js with why.\n'
	);
	process.exit(1);
}

console.log('First few: every long list opens in steps through ShowMore.');
