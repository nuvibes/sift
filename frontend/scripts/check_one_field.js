import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const DRAWN_ON_PURPOSE = 'routes/design/';

const FIELD_BOX = [
	'block-size',
	'height',
	'border',
	'border-radius',
	'background',
	'color',
	'font'
];

const A_COPY = 3;

const ABOUT_A_FIELD = /(^|[\s,>+~])(input|textarea|\.input|\.area|\.field)\b/i;

function styleBlocks(source) {
	const code = withoutComments(source, { markup: false, line: false });
	return [...code.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((match) => match[1]);
}

let count = 0;
const offenders = [];

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (where.startsWith(DRAWN_ON_PURPOSE)) continue;

	for (const block of styleBlocks(await readFile(path, 'utf8'))) {
		for (const match of block.matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
			const [, selector, body] = match;
			if (selector.includes(':hover') || selector.includes(':focus') || selector.includes('@')) {
				continue;
			}
			if (!ABOUT_A_FIELD.test(selector)) continue;
			const restated = FIELD_BOX.filter((name) =>
				new RegExp(String.raw`(?<![-\w])${name}\s*:`).test(body)
			);
			if (restated.length < A_COPY) continue;
			count += 1;
			offenders.push(`${where}  ${selector.trim().split('\n')[0].slice(0, 40)}`);
		}
	}
}

const complaint = await ratchet('one-field', 'fields', count, {
	what: 'field(s) dressed outside app.css',
	instead:
		'Instead: delete the box and keep only what is local to that screen: a width, a\n' +
		'    margin. `app.css` already gives every field its height, padding, edge, corner,\n' +
		'    ground and face, and says what those are.',
	offenders
});

if (complaint) {
	console.error(`\n  ${complaint}\n`);
	process.exit(1);
}

console.log(`One field: ${count} screen(s) still dress one themselves.`);
