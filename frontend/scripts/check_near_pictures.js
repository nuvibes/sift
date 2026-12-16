// A list of pictures asks for the ones near the screen, not every one it holds.
//
// ## The fault
//
// A page of cards is several screenfuls deep, and a browser holds six requests to one server at a
// time. A list that hands every `<img>` its address immediately queues hundreds of requests behind
// each other, and the pictures on screen wait their turn behind the ones nobody has scrolled to.
// `loading="lazy"` does not stop it: the browser's own distance for "near" is more than a page.
//
// ## What counts
//
// Inside an `{#each}` block: an `<img>` whose address is one of the server's picture routes
// (`cropUrl`, `thumbUrl`, `coverUrl`, `faceCoverUrl`) handed straight to `src`, and an `<Avatar>`
// with an address and without `lazy`. A picture asked for through `whenNear` (`$lib/grid/near`,
// `NearCrop`, `Avatar lazy`) is not counted. The DESIGN GALLERY is left out: it draws one of
// each thing.
//
// ## Why a ratchet
//
// The lists left over each hold a known few pictures, all on one screen; it may fall and may never
// rise. The year's cards in Insights (`BeforeAfter`, `Mosaic`, `SessionPath`) are each one card
// drawn whole, with at most a month's few pictures, five tiles or one path; the remote's screen
// (`RemoteScreen`, twice) draws one picture per cell of its layout, which fits the screen it is on.

import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

/** The server's picture routes, as the client builds their addresses. */
const PICTURE_ROUTE = /\b(?:cropUrl|thumbUrl|coverUrl|faceCoverUrl)\s*\(/;

/** The gallery draws one of each thing, never a list somebody scrolls. */
const EXEMPT = /^routes\/design\//;

/** Every tag opened by `<name`, to its closing `>`, with the line it starts on. */
function tags(markup, name) {
	const found = [];
	/* An arrow inside an attribute is not the tag's end. */
	const pattern = new RegExp(`<${name}\\b(?:=>|[^>])*>`, 'g');
	for (const match of markup.matchAll(pattern)) {
		found.push({ at: match.index, text: match[0] });
	}
	return found;
}

/** How many `{#each}` blocks are open at an offset of the markup. */
function eachDepth(markup, offset) {
	const before = markup.slice(0, offset);
	const opened = (before.match(/\{#each\b/g) ?? []).length;
	const closed = (before.match(/\{\/each\}/g) ?? []).length;
	return opened - closed;
}

function lineOf(markup, offset) {
	return markup.slice(0, offset).split('\n').length;
}

const offenders = [];

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (EXEMPT.test(where)) continue;
	const source = await readFile(path, 'utf8');
	/* The markup alone, script and style blanked so offsets and lines still match the file. */
	const blanked = source.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, (block) =>
		block.replace(/[^\n]/g, ' ')
	);
	const markup = withoutComments(blanked, { block: false, line: false });

	for (const tag of tags(markup, 'img')) {
		if (eachDepth(markup, tag.at) <= 0) continue;
		const src = tag.text.match(/\bsrc=\{([^}]*)\}/);
		/* An address held until `near` is the asking-as-it-nears shape. */
		if (!src || !PICTURE_ROUTE.test(src[1]) || /\bnear\b/.test(src[1])) continue;
		offenders.push(`${where}:${lineOf(markup, tag.at)}  <img src={${src[1].trim()}}>`);
	}
	for (const tag of tags(markup, 'Avatar')) {
		if (eachDepth(markup, tag.at) <= 0) continue;
		if (!/\bsrc=/.test(tag.text) || /\blazy\b/.test(tag.text)) continue;
		offenders.push(`${where}:${lineOf(markup, tag.at)}  <Avatar> without lazy`);
	}
}

const complaint = await ratchet('near-pictures', 'askedAtOnce', offenders.length, {
	what: 'pictures in a list asked for whether or not they are near the screen',
	instead:
		"Ask for a list's pictures as they near the screen: `NearCrop` for a face, `Avatar lazy` " +
		'for a person, or `whenNear` from `$lib/grid/near` around anything else.',
	offenders
});

if (complaint) {
	console.error(complaint);
	process.exit(1);
}

console.log(`near-pictures: ${offenders.length} (at the recorded number)`);
