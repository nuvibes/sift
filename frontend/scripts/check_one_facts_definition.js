#!/usr/bin/env node

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = resolve(HERE, '..', 'src');

const ALLOWED = [resolve(SOURCE, 'lib', 'library', 'facts.ts')];

const A_TEST = /\.(test|spec)\.(ts|js)$/;

const TELLS = [
	{
		what: 'a ladder of byte units',
		pattern: /(['"])(?:GB|TB)\1/,
		instead: "import { size } from '$lib/library/facts'"
	},
	{
		what: 'a table of encoder names',
		pattern: /(['"])H\.26[0-9]\1/,
		instead: "import { codec } from '$lib/library/facts'"
	}
];

function* walk(where) {
	for (const entry of readdirSync(where)) {
		const path = join(where, entry);
		if (statSync(path).isDirectory()) {
			yield* walk(path);
			continue;
		}
		if (path.endsWith('.ts') || path.endsWith('.svelte')) yield path;
	}
}

const found = [];
for (const path of walk(SOURCE)) {
	if (ALLOWED.includes(path) || A_TEST.test(path)) continue;
	const lines = readFileSync(path, 'utf8').split('\n');
	lines.forEach((line, index) => {
		for (const tell of TELLS) {
			if (tell.pattern.test(line)) {
				found.push({ where: `${relative(SOURCE, path)}:${index + 1}`, tell, line: line.trim() });
			}
		}
	});
}

if (found.length > 0) {
	console.error(`\nA file's facts are worked out in more than one place:\n`);
	for (const one of found) {
		console.error(`  ${one.where}`);
		console.error(`    ${one.line}`);
		console.error(`    ^ ${one.tell.what}. Use ${one.tell.instead} instead.\n`);
	}
	console.error(
		'src/lib/library/facts.ts is where a size, a length, a rate, a shape, an encoder and a bit depth\n' +
			'are written down. A second copy is not a second opinion: it is the same fact spelled two\n' +
			'ways on two surfaces of one page, and nothing but reading the page will find it.\n'
	);
	process.exit(1);
}

console.log(`one facts definition: clean (${ALLOWED.length} file holds them)`);
