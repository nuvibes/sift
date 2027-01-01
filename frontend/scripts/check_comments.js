import { readFile } from 'node:fs/promises';
import { join, relative } from 'node:path';

import { commentFaults } from './lib/comments.js';
import { everyFile, FRONTEND, SOURCE } from './lib/tree.js';

const REPO = join(FRONTEND, '..');
const AT_LEAST = 2500;
const PLANTED = 'GateFixture';
const KINDS = ['.ts', '.js', '.mjs', '.cjs', '.svelte', '.css', '.html'];
const MADE = ['frontend/src/lib/api/schema.d.ts'];
const TREES = [
	SOURCE,
	join(FRONTEND, 'e2e'),
	join(FRONTEND, 'scripts'),
	join(REPO, 'desktop', 'src'),
	join(REPO, 'desktop', 'test'),
	join(REPO, 'desktop', 'scripts'),
	join(REPO, 'docs-site', 'src')
];

/** @type {string[]} */
const found = [];
let read = 0;
for (const tree of TREES)
	for (const path of await everyFile(tree, KINDS)) {
		const where = relative(REPO, path).replaceAll('\\', '/');
		const name = where.split('/').pop() ?? '';
		if (MADE.includes(where) || name.startsWith(PLANTED)) continue;
		if (where.startsWith('frontend/src/routes/design/')) continue;
		read += 1;
		for (const { line, why } of commentFaults(where, await readFile(path, 'utf8')))
			found.push(`${where}:${line}: ${why}`);
	}

if (read < AT_LEAST) {
	console.error(`comments: only ${read} files read; the walk has stopped finding them.`);
	process.exit(1);
}
if (found.length > 0) {
	console.error(`\n  ${found.join('\n  ')}`);
	process.exit(1);
}
