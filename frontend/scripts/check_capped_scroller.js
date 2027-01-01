import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const THE_SCROLLER = 'lib/components/common/Scroller.svelte';

const CEILING_DECLARATION = /(?:max-block-size|max-height)\s*:\s*([^;}]*)/gi;

const NO_CEILING = /^(?:none|initial|unset|revert|revert-layer)$/i;

// quirk: A regex's \s* before a negative lookahead can backtrack to zero and let the refused value through
function hasACeiling(body) {
	CEILING_DECLARATION.lastIndex = 0;
	for (const [, value] of body.matchAll(CEILING_DECLARATION)) {
		if (!NO_CEILING.test(value.trim())) return true;
	}
	return false;
}

const HAS_ITS_OWN_WAY =
	/(?:^|[\s>(])(?:video|img|canvas|iframe|picture)(?![\w-])[^\s>]*$|\.(?:scroll-root|sheet|ui-menu)(?![\w-])[^\s>]*$/;

function styleOf(source) {
	const block = source.match(/<style[^>]*>([\s\S]*?)<\/style>/);
	return block ? withoutComments(block[1], { markup: false, line: false }) : '';
}

function rules(style) {
	const found = [];
	const pattern = /([^{}]+)\{([^{}]*)\}/g;
	let match;
	while ((match = pattern.exec(style)) !== null) found.push([match[1].trim(), match[2]]);
	return found;
}

const offenders = [];

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (where === THE_SCROLLER) continue;
	const source = await readFile(path, 'utf8');

	const style = styleOf(source);
	if (!style) continue;

	for (const [selector, body] of rules(style)) {
		if (!hasACeiling(body)) continue;
		if (/overflow(?:-block|-inline|-x|-y)?\s*:/.test(body)) continue;
		if (/grid-template-rows\s*:/.test(body)) continue;
		if (/(?:^|[;\s])(?:object-fit|aspect-ratio|resize)\s*:/.test(body)) continue;
		if (HAS_ITS_OWN_WAY.test(selector)) continue;
		offenders.push(`${where}  ${selector.replace(/\s+/g, ' ')}`);
	}
}

const complaint = await ratchet('capped-scroller', 'cappedWithoutAHeight', offenders.length, {
	what: 'capped boxes that say nothing of their overflow',
	instead:
		'A `max-block-size` with no `overflow` beside it does not scroll, it SPILLS, and a ' +
		'Scroller inside one lays out at its full content height and paints out of the box.\n' +
		'    Fix it one of three ways: put the cap on `.something :global(.scroll-root)`, give the ' +
		'capped box `grid-template-rows: minmax(0, 1fr)`, or declare its `overflow` and mean it.',
	offenders
});

if (complaint) {
	console.error(complaint);
	process.exit(1);
}

console.log(`capped-scroller: ${offenders.length} (at the recorded number)`);
