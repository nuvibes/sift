import { readFile } from 'node:fs/promises';
import { join, relative } from 'node:path';

import { everySvelteFile, ratchet, recorded, SOURCE } from './lib/tree.js';

const PANES = join(SOURCE, 'lib', 'settings-ui');

const FIELD = /<Field[\s/>]/g;

const FORM = /<FormCard[\s/>][\s\S]*?<\/FormCard>/g;

function outsideAForm(source) {
	return source.replace(FORM, (found) => found.replace(/[^\n]/g, ' '));
}

const AT_LEAST = 20;

for (const yes of ['<Field label="x">', '<Field/>', '<Field\n\tlabel="x"']) {
	FIELD.lastIndex = 0;
	if (!FIELD.test(yes)) {
		console.error(`The pattern failed to match ${JSON.stringify(yes)}, which it must.`);
		process.exit(1);
	}
}
FIELD.lastIndex = 0;
if (FIELD.test('<FieldSet>')) {
	console.error('The pattern matched <FieldSet>, which is a different component.');
	process.exit(1);
}
FIELD.lastIndex = 0;

for (const [source, left] of [
	['<FormCard><Field label="x" /></FormCard>', 0],
	['<FormCard><Field /></FormCard>\n<Field />', 1],
	['<FormCard><Field /></FormCard>\n<Field />\n<FormCard><Field /></FormCard>', 1],
	['<Field />', 1]
]) {
	const got = outsideAForm(source).match(FIELD)?.length ?? 0;
	FIELD.lastIndex = 0;
	if (got !== left) {
		console.error(
			`Blanking forms out of ${JSON.stringify(source)} left ${got} field(s), and it must leave ${left}.`
		);
		process.exit(1);
	}
}

const NOT_A_PANE = {};

const found = [];
let read = 0;
const excusing = new Set();

for (const path of await everySvelteFile(PANES)) {
	read += 1;
	const source = await readFile(path, 'utf8');
	const uses = outsideAForm(source).match(FIELD)?.length ?? 0;
	FIELD.lastIndex = 0;
	const where = relative(PANES, path).split('\\').join('/');
	if (where in NOT_A_PANE) {
		if (uses > 0) excusing.add(where);
		continue;
	}
	if (uses > 0) found.push({ where, uses });
}

const inert = Object.keys(NOT_A_PANE).filter((name) => !excusing.has(name));
if (inert.length > 0) {
	console.error(
		'These are named in NOT_A_PANE and are excusing nothing: the file has gone, or it draws\n' +
			'no stacked field at all:\n  ' +
			inert.join('\n  ') +
			'\n\nRemove them. An entry that changes no outcome cannot be told from one that does.'
	);
	process.exit(1);
}

if (read < AT_LEAST) {
	console.error(
		`Only ${read} components were read under settings-ui, and there should be at least ${AT_LEAST}.\n` +
			'The walk found nothing to check, which is not the same as nothing being wrong.'
	);
	process.exit(1);
}

const total = found.reduce((sum, one) => sum + one.uses, 0);

const complaint = await ratchet('settings-row', 'fields', total, {
	what: 'stacked form field(s) on a settings pane, outside any FormCard',
	instead:
		'A settings ROW is `SettingRow` (from the registry) or `LabelledRow` (for a value the\n' +
		'    pane holds itself). `Field` is for a FORM, and a form on a pane goes inside a\n' +
		'    `FormCard`, which is not counted at all, so a real form costs this number nothing.\n' +
		'    The recorded number may never be raised.',
	offenders: found.map((one) => `${one.where}: ${one.uses}`)
});

if (complaint) {
	console.error(complaint);
	process.exit(1);
}

console.log(
	`settings rows: ${total} stacked form field(s) on a pane, outside a FormCard ` +
		`(baseline ${(await recorded('settings-row')).fields})`
);
