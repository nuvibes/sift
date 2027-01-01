import { readFile } from 'node:fs/promises';

import { estimatesWrittenIn } from './lib/estimate-format.js';
import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const THE_FORMATTER = 'lib/shell/when.ts';

const A_TEST = /\.(test|spec)\.ts$/;

const offenders = [];

for (const path of await everyFile(SOURCE, ['.ts', '.svelte', '.js'])) {
	const where = fromSource(path);
	if (where === THE_FORMATTER || A_TEST.test(where) || where.endsWith('.d.ts')) continue;
	for (const { line, what } of estimatesWrittenIn(withoutComments(await readFile(path, 'utf8')))) {
		offenders.push(`${where}:${line}  ${what}`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} estimate(s) worded outside lib/shell/when.ts:\n    ` +
			offenders.join('\n    ') +
			'\n  Instead: `sayWindow(low, high)` or `sayAtLeast(seconds)` from $lib/shell/when. A single figure is `sayWindow(s, s)`.\n'
	);
	process.exit(1);
}

console.log('One estimate format: every estimate is worded by lib/when.ts.');
