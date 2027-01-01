import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';
import { basename } from 'node:path';

import {
	greyedWithoutAHint,
	headingOnALabel,
	labelAndHint,
	passesTitleOn,
	sayTheirWhy,
	titleThroughAComponent
} from './lib/tips.js';

const SKIPPED = ['lib/components/common/', 'routes/design/'];

const greyed = [];
const refused = [];

const files = new Map();
for (const path of await everySvelteFile(SOURCE)) {
	files.set(path, withoutComments(await readFile(path, 'utf8')));
}
const leaky = new Set(
	[...files].filter(([, code]) => passesTitleOn(code)).map(([path]) => basename(path, '.svelte'))
);

const saying = sayTheirWhy(
	new Map([...files].map(([path, code]) => [basename(path, '.svelte'), code]))
);

for (const [path, code] of files) {
	const where = fromSource(path);
	if (/\.test\.svelte$/.test(where)) continue;
	for (const { line, name } of titleThroughAComponent(code, leaky)) {
		refused.push(`${where}:${line}  a bare title on <${name}>, the browser's tooltip: use Tooltip`);
	}
	if (SKIPPED.some((one) => where.startsWith(one))) continue;
	for (const line of greyedWithoutAHint(code, saying)) greyed.push(`${where}:${line}`);
	for (const line of labelAndHint(code))
		refused.push(`${where}:${line}  a Label and a Hint on one control`);
	for (const line of headingOnALabel(code))
		refused.push(`${where}:${line}  a Tooltip with a heading: use Hint`);
}

const complaints = [...refused];
const fell = await ratchet('tips', 'greyedWithoutAHint', greyed.length, {
	what: 'greyed controls with no Hint saying why',
	instead:
		'Wrap the control in a Hint whose sentence is the reason the code greys it (GREYED), or name a press in flight: disabled={momentary(saving)}.',
	offenders: greyed
});
if (fell) complaints.push(fell);

if (complaints.length > 0) {
	console.error(complaints.join('\n'));
	process.exit(1);
}
console.log(`ok   tips: ${greyed.length} greyed controls still without a Hint, none rising`);
