#!/usr/bin/env node

import { readFile } from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';

import { copyIn } from './lib/copy.js';
import { shellFiles } from './lib/copy-shell.js';
import { FRONTEND, SOURCE, everyFile } from './lib/tree.js';

const REPO = join(FRONTEND, '..');

/** @param {string} where the path from the repository root */
const skipped = (where) =>
	/\.test\.|\.d\.ts$/.test(where) || where.startsWith('frontend/src/routes/design/');

/** @param {string} path */
const resolver = (path) => (/** @type {string} */ specifier) => {
	try {
		return readFileSync(resolve(dirname(path), `${specifier}.ts`), 'utf8');
	} catch {
		return null;
	}
};

const found = [];
const unreadable = [];
for (const path of [
	...(await everyFile(SOURCE, ['.svelte', '.ts'])),
	...(await shellFiles()).map((one) => one.path)
]) {
	const where = relative(REPO, path).replaceAll('\\', '/');
	if (skipped(where)) continue;
	const named = where.startsWith('frontend/src/')
		? relative(SOURCE, path).replaceAll('\\', '/')
		: where;
	for (const one of copyIn(await readFile(path, 'utf8'), named, resolver(path))) {
		if (one.kind === 'unreadable') unreadable.push(`${where}: ${one.text}`);
		else
			found.push({
				path: where,
				line: one.line,
				text: one.text,
				kind: one.kind,
				control: one.control
			});
	}
}
if (unreadable.length > 0) {
	console.error(`copy_dump: a file the reader could not parse:\n  ${unreadable.join('\n  ')}`);
	process.exit(1);
}
process.stdout.write(JSON.stringify(found));
