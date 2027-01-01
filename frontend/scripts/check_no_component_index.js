import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everyFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const COMPONENTS = join(SOURCE, 'lib', 'components');
const HANDS_ON = /export\s+(?:\*|(?:type\s+)?\{[^}]*\})\s+from\s+'[^']+\.svelte'/g;

const files = await everyFile(COMPONENTS, ['.ts', '.js']);
if (files.length < 40) {
	console.error(
		`component-index: found only ${files.length} modules under src/lib/components. That is too few to be right.`
	);
	process.exit(1);
}

const found = [];
for (const path of files) {
	const handed = withoutComments(await readFile(path, 'utf8'), { markup: false }).match(HANDS_ON);
	if (handed) found.push(`${fromSource(path)}: hands on ${handed.length} component(s)`);
}

if (found.length > 0) {
	console.error('\nA file imports the component it uses, from the component itself.\n');
	for (const one of found) console.error(`  ${one}`);
	console.error(
		'\n  A module that hands components on makes every file that uses one depend on all of them, so a change to one\n' +
			"  asks for the tests of them all. Write import Button from '$lib/components/common/Button.svelte'.\n"
	);
	process.exit(1);
}

console.log(`component-index: ${files.length} modules, none hands a component on`);
