import { readFile, readdir } from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import { basename, join } from 'node:path';

import { declaredNames, loadSearchModule, said, unfoundIn } from './lib/settings-search-covers.js';
import { everySvelteFile, fromSource, SOURCE } from './lib/tree.js';

const PANES = join(SOURCE, 'lib', 'settings-ui');

const AT_LEAST = 20;

const NOT_A_PANE = /\.test\.svelte$|Probe/;

/** @type {Record<string, Record<string, string>>}
 */
const EXCUSED = {
	'DatabaseSwitcher.svelte': {
		'Name for the copy': 'a box of the Duplicate form, found by that row'
	},
	'FingerprintSubscriptions.svelte': {
		Name: 'a box of the Subscribe form, found by its heading',
		Address: 'a box of the Subscribe form, found by its heading'
	},
	'FromStash.svelte': {
		'Name for the new library': 'a box under Migrate from Stash, found by that row'
	},
	'GraphicsCard.svelte': {
		'Response from the GPU': 'the answer to Test the GPU, found by that row',
		'Last download': 'the answer to Download the GPU runtime, found by that row'
	},
	'Recorder.svelte': {
		'What was slow': 'the answer to Record something slow, drawn only once a recording stops',
		'Requests, slowest first': 'a list of that answer, found by Record something slow',
		'Database statements, slowest first': 'a list of that answer, found by Record something slow',
		'CPU while recording': 'a chart of that answer, found by Record something slow',
		'Earlier recordings': 'drawn only once a recording is kept, found by Record something slow'
	},
	'NetworkSharing.svelte': { Address: 'a fact of Network sharing, found by that heading' },
	'Profile.svelte': {
		'Current password': 'a box of the Password form, found by Password',
		'New password': 'a box of the Password form, found by Password',
		'New password again': 'a box of the Password form, found by Password',
		'Your password': 'a box of the PIN form, found by PIN',
		'New PIN': 'a box of the PIN form, found by PIN'
	},
	'StashBoxes.svelte': {
		'Connect through': 'a box of the stash-box form, found by Stash-boxes',
		'New key': 'a box of the stash-box form, found by Stash-boxes',
		Name: 'a box of the stash-box form, found by Stash-boxes',
		Address: 'a box of the stash-box form, found by Stash-boxes',
		Key: 'a box of the stash-box form, found by Stash-boxes'
	},
	'ThemeChoices.svelte': {
		Background: 'a registered setting, drawn as a swatch',
		Accent: 'a registered setting, drawn as a swatch',
		Font: 'the heading over two registered typeface settings',
		Main: 'a registered setting, drawn as a swatch',
		Secondary: 'a registered setting, drawn as a swatch'
	},
	'Tunnels.svelte': {
		Name: 'a box of the Import a tunnel form, found by Tunnels',
		Configuration: 'a box of the Import a tunnel form, found by Tunnels'
	},
	'UnlockField.svelte': { 'Your password': 'the box of the unlock row, found by that row' },
	'Users.svelte': {
		'New guest': 'the form Add a guest opens, found by Guests',
		'First password': 'a box of the new guest form, found by Guests',
		'First password again': 'a box of the new guest form, found by Guests',
		'New password': 'a box of the reset password form for a guest',
		'New password again': 'a box of the reset password form for a guest'
	}
};

const loaded = new Map();
const load = (/** @type {string} */ module) =>
	loadSearchModule(module, (name) => readFileSync(join(PANES, `${name}.ts`), 'utf8'), loaded);

const modules = (await readdir(PANES))
	.filter((name) => name.endsWith('.search.ts'))
	.map((name) => name.replace(/\.ts$/, ''));
const declared = declaredNames(modules, load);

const files = (await everySvelteFile(PANES)).filter((path) => !NOT_A_PANE.test(path));
if (files.length < AT_LEAST || declared.size < 20) {
	console.error(
		`\n  settings-search: read ${files.length} panes and ${declared.size} declared names under ` +
			`${fromSource(PANES)}. That is too few to be right.\n`
	);
	process.exit(1);
}

const offenders = [];
for (const path of files) {
	const file = basename(path);
	const excused = new Set(Object.keys(EXCUSED[file] ?? {}).map(said));
	const source = await readFile(path, 'utf8');
	for (const one of unfoundIn(source, declared, load, excused)) {
		offenders.push(`${fromSource(path)}:${one.line}  "${one.words}"`);
	}
}

const stale = [];
for (const [file, names] of Object.entries(EXCUSED)) {
	const path = join(PANES, file);
	let source = '';
	try {
		source = await readFile(path, 'utf8');
	} catch {
		stale.push(`${file} (no such pane)`);
		continue;
	}
	const drawn = new Set(unfoundIn(source, new Set(), load).map((one) => said(one.words)));
	for (const words of Object.keys(names)) {
		if (!drawn.has(said(words))) stale.push(`${file}  "${words}"`);
	}
}

if (offenders.length > 0 || stale.length > 0) {
	if (offenders.length > 0) {
		console.error(
			`\n  settings-search: ${offenders.length} name(s) drawn on a settings pane that the search ` +
				`cannot find:\n    ${offenders.join('\n    ')}\n\n` +
				"  Declare each as an entry in that pane's `SEARCHABLE` (its `.search.ts`), named from the\n" +
				'  same constant the pane draws, with the words somebody would type as `keywords`. A name\n' +
				'  that is not a setting goes in EXCUSED in this file, with the reason.\n'
		);
	}
	if (stale.length > 0) {
		console.error(
			`\n  settings-search: ${stale.length} excuse(s) name nothing the pane draws:\n    ` +
				`${stale.join('\n    ')}\n\n  Remove them.\n`
		);
	}
	process.exit(1);
}

console.log(
	`Settings search: every name on ${files.length} panes is one of ${declared.size} declared entries.`
);
