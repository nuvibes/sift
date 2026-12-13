// Every press has a name and every focus a role, so a screen reader can say what it landed on.
//
// What is refused is in `lib/accessible-names.js`, which the unit suite drives with planted markup
// (`src/lib/build/accessible-names-gate.test.ts`): a button, a link, a `Pressable` or a
// `role="button"` holding only pictures and carrying no `aria-label`, `aria-labelledby` or `title`;
// and a plain element with a `tabindex` and a click handler and no `role`. The compiler's own
// accessibility warnings read neither a component's children nor a line under `svelte-ignore`, so
// this reads the source itself. Both are ratchets, recorded at zero.

import { readFile } from 'node:fs/promises';

import { accessibleNameFaultsIn } from './lib/accessible-names.js';
import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

/** A test plants what it asserts about. */
const A_TEST = /\.test\.svelte$/;

/** Far below the real count: it catches a walk or a reader that has stopped finding presses. */
const AT_LEAST = 200;

const unnamed = [];
const roleless = [];
let read = 0;

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (A_TEST.test(where)) continue;
	const found = accessibleNameFaultsIn(withoutComments(await readFile(path, 'utf8')));
	read += found.presses;
	for (const { line, what } of found.unnamed) unnamed.push(`${where}:${line}  ${what}`);
	for (const { line, what } of found.roleless) roleless.push(`${where}:${line}  ${what}`);
}

let failed = false;

if (read < AT_LEAST) {
	console.error(
		`\n  Only ${read} presses were read, and there are several hundred. The walk or the reader has` +
			' stopped finding them, so a clean report here would mean nothing.\n'
	);
	failed = true;
}

for (const [key, list, what, instead] of [
	[
		'unnamed',
		unnamed,
		'presses with no accessible name',
		'Give it an aria-label in the words the screen already uses for the thing it presses.'
	],
	[
		'roleless',
		roleless,
		'focusable, pressable elements with no role',
		'Use a real button or link, or give the element the role its behaviour has.'
	]
]) {
	const complaint = await ratchet('accessible-names', key, list.length, {
		what,
		instead,
		offenders: list
	});
	if (complaint) {
		console.error(`\n  ${complaint}\n`);
		failed = true;
	}
}

if (failed) process.exit(1);

console.log(`Accessible names: ${read} presses read; every one named, every focus given a role.`);
