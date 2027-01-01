import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const PICTURE_ROUTE = /\b(?:cropUrl|thumbUrl|coverUrl|faceCoverUrl)\s*\(/;

const EXEMPT = /^routes\/design\//;

function tags(markup, name) {
	const found = [];
	const pattern = new RegExp(`<${name}\\b(?:=>|[^>])*>`, 'g');
	for (const match of markup.matchAll(pattern)) {
		found.push({ at: match.index, text: match[0] });
	}
	return found;
}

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
	const blanked = source.replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/g, (block) =>
		block.replace(/[^\n]/g, ' ')
	);
	const markup = withoutComments(blanked, { block: false, line: false });

	for (const tag of tags(markup, 'img')) {
		if (eachDepth(markup, tag.at) <= 0) continue;
		const src = tag.text.match(/\bsrc=\{([^}]*)\}|\bpicture\(\(\) =>([\s\S]*?)\)\}/);
		const address = src?.[1] ?? src?.[2] ?? '';
		if (!PICTURE_ROUTE.test(address) || /\bnear\b/.test(address)) continue;
		offenders.push(`${where}:${lineOf(markup, tag.at)}  <img> of ${address.trim()}`);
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
