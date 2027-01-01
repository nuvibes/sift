import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { bareFieldsIn } from './lib/settings-fields.js';
import { everySvelteFile, fromSource, ratchet, SOURCE } from './lib/tree.js';

const PANES = join(SOURCE, 'lib', 'settings-ui');

const AT_LEAST = 20;

const NOT_A_PANE = /\.test\.svelte$|Probe/;

const files = (await everySvelteFile(PANES)).filter((path) => !NOT_A_PANE.test(path));
if (files.length < AT_LEAST) {
	console.error(
		`\n  settings-fields: read only ${files.length} panes under ${fromSource(PANES)}.\n`
	);
	process.exit(1);
}

let count = 0;
const offenders = [];

for (const path of files) {
	const found = bareFieldsIn(await readFile(path, 'utf8'));
	if (found === 0) continue;
	count += found;
	offenders.push(`${fromSource(path)}  ${found}`);
}

const complaint = await ratchet('settings-fields', 'bare', count, {
	what: 'bare Field(s) on a settings pane',
	instead:
		'Instead: draw it as `FieldRow` (lib/settings-ui/FieldRow.svelte), the same snippet\n' +
		"    for the box and the form's press beside the box of the field it saves.",
	offenders
});

if (complaint) {
	console.error(`\n  ${complaint}\n`);
	process.exit(1);
}

console.log(`Settings fields: ${count} bare field(s) on ${files.length} panes.`);
