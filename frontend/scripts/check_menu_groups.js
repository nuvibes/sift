import { readFile } from 'node:fs/promises';

import { menuFaultsIn } from './lib/menu-groups.js';
import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const PRIMITIVES = 'lib/components/common/';

const A_TEST = /\.(test|spec)\.ts$|\.test\.svelte$/;

const offenders = [];

for (const path of await everyFile(SOURCE, ['.ts', '.svelte'])) {
	const where = fromSource(path);
	if (A_TEST.test(where) || where.endsWith('.d.ts')) continue;
	const code = withoutComments(await readFile(path, 'utf8'));
	for (const { line, what } of menuFaultsIn(code, { primitive: where.startsWith(PRIMITIVES) })) {
		offenders.push(`${where}:${line}  ${what}`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} menu(s) not divided into groups:\n    ` +
			offenders.join('\n    ') +
			'\n  Instead: give each declared verb a `group` (see VerbGroup in' +
			' lib/components/common/verbs.ts), and wrap each part of a menu written as markup in a' +
			' ContextMenuGroup, which draws the line in front of it.\n'
	);
	process.exit(1);
}

console.log('Menu groups: every menu is divided by its groups, and no line is placed by hand.');
