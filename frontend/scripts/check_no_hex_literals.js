import { readFile } from 'node:fs/promises';
import { join, relative } from 'node:path';

import { everyFile, FRONTEND, SOURCE } from './lib/tree.js';

const root = FRONTEND;
const SRC = SOURCE;

const TOKEN_FILE = join(SRC, 'app.css');

const ALLOWED = new Set([
	join(SRC, 'lib/shell/titlebar.svelte.test.ts'),
	join(SRC, 'lib/theme/accent.test.ts'),
	join(SRC, 'lib/settings-ui/ThemeChoices.cover.test.ts')
]);

const LOOKS_AT = new Set(['.svelte', '.css', '.ts', '.js']);

const HEX = /(?<![\w&])#[0-9a-fA-F]{3,8}\b/g;

const offences = [];

for (const path of await everyFile(SRC, [...LOOKS_AT])) {
	if (path === TOKEN_FILE || ALLOWED.has(path)) continue;

	const text = await readFile(path, 'utf8');
	for (const [index, line] of text.split('\n').entries()) {
		for (const match of line.matchAll(HEX)) {
			if (![3, 4, 6, 8].includes(match[0].length - 1)) continue;
			offences.push(`${relative(root, path)}:${index + 1}  ${match[0]}  ${line.trim()}`);
		}
	}
}

if (offences.length > 0) {
	console.error('A colour is written where no theme can reach it:\n');
	for (const offence of offences) console.error(`  ${offence}`);
	console.error(
		'\nEvery colour comes from a token in src/app.css. If the one you want is not there, it is ' +
			'a design decision and not a local one: add it there, or use the token that means what ' +
			'you mean.'
	);
	process.exit(1);
}

console.log('ok   no colours outside the token layer');
