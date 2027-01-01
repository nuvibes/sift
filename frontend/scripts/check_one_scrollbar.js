import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const THE_SCROLLER = 'lib/components/common/Scroller.svelte';

const OWN_SCROLL =
	/overflow(-x|-y)?\s*:\s*(auto|scroll)|scrollbar-width\s*:|scrollbar-color\s*:|::-webkit-scrollbar/g;

function stylesOf(body) {
	const opens = body.indexOf('<style>');
	if (opens === -1) return '';
	return withoutComments(body.slice(opens, body.lastIndexOf('</style>')), {
		markup: false,
		line: false
	});
}

const offenders = [];
let total = 0;

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (where === THE_SCROLLER) continue;

	const found = stylesOf(await readFile(path, 'utf8')).match(OWN_SCROLL)?.length ?? 0;
	if (found === 0) continue;
	total += found;
	offenders.push({ where, found });
}

const scanned = (await everySvelteFile(SOURCE)).length;
if (scanned < 100) {
	console.error(
		`\none-scrollbar: only ${scanned} components found under src/.\n` +
			`  That is too few to be right: the tree moved, or this gate is reading the wrong one.\n`
	);
	process.exit(1);
}

const complaint = await ratchet('one-scrollbar', 'ownScroll', total, {
	what: 'screens declaring their own scrolling',
	instead:
		`Wrap the content in Scroller instead: it keeps the browser's own scrolling and replaces\n` +
		`    only the bar, so the region looks and measures the same as every other one.\n` +
		`    Put the ceiling on the box that SCROLLS, not on the content: a max-block-size with no\n` +
		`    overflow beside it does not scroll, it CLIPS, and the two look identical in a stylesheet.`,
	offenders: offenders.sort((a, b) => b.found - a.found).map((one) => `${one.found}x  ${one.where}`)
});

if (complaint) {
	console.error(`\nOne scrollbar, drawn in one place.\n`);
	console.error(`  ${complaint}\n`);
	process.exit(1);
}

console.log(`one-scrollbar: ${total} screens declaring their own scroll (at the recorded number)`);
