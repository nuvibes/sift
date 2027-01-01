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

const ANCHORED_AT_THE_ROOT =
	/\.[\w-]+[^{}]*:global\(\s*\.scroll-root\s*\)[^{}]*\{[^{}]*(?:max-block-size|max-height)\s*:/;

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
	if (!/<Scroller\b/.test(source)) continue;

	const style = styleOf(source);
	if (!style) continue;
	if (ANCHORED_AT_THE_ROOT.test(style)) continue;

	for (const [selector, body] of rules(style)) {
		if (!hasACeiling(body)) continue;
		if (/overflow(?:-block|-inline|-x|-y)?\s*:/.test(body)) continue;
		if (/grid-template-rows\s*:/.test(body)) continue;
		if (/^(?:video|img|canvas|iframe)\b/.test(selector)) continue;
		offenders.push(`${where}  ${selector.replace(/\s+/g, ' ')}`);
	}
}

const complaint = await ratchet('capped-scroller', 'cappedWithoutAHeight', offenders.length, {
	what: 'capped boxes around a Scroller with no height',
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
