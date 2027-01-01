import { readFile } from 'node:fs/promises';
import { join, relative } from 'node:path';

import { everyFile, FRONTEND, SOURCE, withoutComments } from './lib/tree.js';

const root = FRONTEND;
const SRC = SOURCE;
const GLOBAL_CSS = join(SRC, 'app.css');

const FOREIGN_PREFIXES = ['--bits-'];

function declaredIn(text) {
	return new Set([...text.matchAll(/(--[a-z0-9-]+)\s*:/gi)].map((match) => match[1]));
}

const blankComments = (css) => withoutComments(css, { markup: false, line: false });

const global = declaredIn(blankComments(await readFile(GLOBAL_CSS, 'utf8')));

const offences = [];

for (const path of await everyFile(SRC, ['.svelte', '.css'])) {
	const text = await readFile(path, 'utf8');
	const where = relative(root, path);

	const styleAt = path.endsWith('.svelte') ? text.indexOf('<style>') : 0;
	if (styleAt < 0) continue;
	const styles = blankComments(text.slice(styleAt));

	const local = declaredIn(styles);
	for (const match of text.matchAll(/style:(--[a-z0-9-]+)/gi)) local.add(match[1]);

	for (const match of styles.matchAll(/var\(\s*(--[a-z0-9-]+)\s*([,)])/gi)) {
		const [, name, next] = match;
		if (next === ',') continue;
		if (global.has(name) || local.has(name)) continue;
		if (FOREIGN_PREFIXES.some((prefix) => name.startsWith(prefix))) continue;
		const line = styles.slice(0, match.index).split('\n').length;
		offences.push(`${where}:${line}  var(${name})`);
	}
}

if (offences.length > 0) {
	console.error('Design tokens that do not exist:\n');
	for (const offence of offences) console.error(`  ${offence}`);
	console.error(
		'\nA custom property that was never defined is not an error in CSS. The declaration using it ' +
			'is discarded and the element inherits instead, so a heading silently comes out at body ' +
			'size and nothing anywhere says so. Define the token in app.css, or use the one that ' +
			'already means what you want.'
	);
	process.exit(1);
}

console.log(`ok   every token resolves (${global.size} defined in app.css)`);
