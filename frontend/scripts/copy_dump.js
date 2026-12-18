#!/usr/bin/env node
// Every string a person reads in the client and in the desktop shell, as JSON, for
// `scripts/check_copy.py`, which writes them out for Vale. Read by `lib/copy.js`, the reader the
// client's copy gates share, so Vale sees exactly the strings those gates see.
//
//     node scripts/copy_dump.js > copy.json
//
// Prints `[{ path, line, text, kind, control }]`, `path` from the repository root. Tests, generated
// declarations and the component gallery are left out, as `check_vocabulary.js` leaves them out.

import { readFile } from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';

import { copyIn } from './lib/copy.js';
import { FRONTEND, SOURCE, everyFile } from './lib/tree.js';

const REPO = join(FRONTEND, '..');
const DESKTOP = join(REPO, 'desktop', 'src');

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
for (const [root, extensions] of [
	[SOURCE, ['.svelte', '.ts']],
	[DESKTOP, ['.ts']]
]) {
	for (const path of await everyFile(/** @type {string} */ (root), extensions)) {
		const where = relative(REPO, path).replaceAll('\\', '/');
		if (skipped(where)) continue;
		// `lib/copy.js` and the client gates name a file from `frontend/src`; the shell's by its own.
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
}
if (unreadable.length > 0) {
	console.error(`copy_dump: a file the reader could not parse:\n  ${unreadable.join('\n  ')}`);
	process.exit(1);
}
process.stdout.write(JSON.stringify(found));
