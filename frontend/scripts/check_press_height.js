import { readFile } from 'node:fs/promises';

import { pressHeightFaultsIn } from './lib/press-height.js';
import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const A_TEST = /\.test\.(svelte|ts)$|\.svelte\.test\.ts$/;

const AT_LEAST = 500;

const files = (await everyFile(SOURCE, ['.svelte', '.ts', '.css'])).filter(
	(path) => !A_TEST.test(path)
);
if (files.length < AT_LEAST) {
	console.error(`\n  press-height: read only ${files.length} files under src.\n`);
	process.exit(1);
}

const offenders = [];

for (const path of files) {
	const where = fromSource(path);
	for (const { line, what } of pressHeightFaultsIn(
		withoutComments(await readFile(path, 'utf8')),
		where
	)) {
		offenders.push(`${where}:${line}  ${what}`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} press(es) off the one height:\n    ` +
			offenders.join('\n    ') +
			'\n  Instead: a press names no size; a holder that is itself small (a toast, a Notice,' +
			' a row of Library tasks or Downloads, a player bar, a card or tile of its own)' +
			' gives `PressSize size="small"` and is listed in `lib/press-height.js`; a settings' +
			" row's press is the plain button with its glyph.\n"
	);
	process.exit(1);
}

console.log(`Press height: every press is the one height, ${files.length} files read.`);
