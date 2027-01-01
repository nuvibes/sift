import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const SCOPES = [
	join(SOURCE, 'lib', 'settings-ui'),
	join(SOURCE, 'routes', 'settings'),
	join(SOURCE, 'lib', 'library'),
	join(SOURCE, 'lib', 'jobs')
];

const THE_MECHANISM = {
	'lib/settings-ui/SettingsTitle.svelte':
		"the section's title: the one h1 every section and sub-page gets, with its icon",
	'lib/settings-ui/Documentation.svelte':
		"the docs site's pages: their own headings, a level under the title, for a screen reader to step through"
};

const ELEMENT = /<h[1-6][\s>/]|\brole=["']heading["']/g;

const HEADING_SELECTOR = /(^|[\s,>+~(])h[1-6](?=$|[\s,.:#[)>+~])/;

const RULE = /([^{}]+)\{/g;

const AT_LEAST = 40;

function elementsIn(code) {
	return code.match(ELEMENT)?.length ?? 0;
}

function headingRulesIn(code) {
	let found = 0;
	for (const block of code.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)) {
		for (const rule of block[1].matchAll(RULE)) {
			const selector = rule[1].trim();
			if (selector.startsWith('@')) continue;
			if (HEADING_SELECTOR.test(selector)) found += 1;
		}
	}
	return found;
}

const PLANT =
	'<h2 id="x">Words</h2>\n<div role="heading">W</div>\n<style>\n\t.block h3,\n\t.other {\n\t\tfont: var(--text-h2);\n\t}\n\t:global(h1) {\n\t\tmargin: 0;\n\t}\n\t.h2x {\n\t\tmargin: 0;\n\t}\n</style>';
if (elementsIn(PLANT) !== 2 || headingRulesIn(PLANT) !== 2) {
	console.error(
		`settings-headings: the patterns no longer find a planted heading (elements ${elementsIn(PLANT)} of 2, ` +
			`rules ${headingRulesIn(PLANT)} of 2). The gate is blind; fix it before trusting a zero.`
	);
	process.exit(1);
}

const offenders = [];
const excusing = new Set();
let read = 0;

for (const scope of SCOPES) {
	for (const path of await everySvelteFile(scope)) {
		if (/\.test\.svelte$|(Harness|Probe)\.svelte$/.test(path)) continue;
		read += 1;
		const where = fromSource(path);
		const code = withoutComments(await readFile(path, 'utf8'));
		const count = elementsIn(code) + headingRulesIn(code);
		if (where in THE_MECHANISM) {
			if (count > 0) excusing.add(where);
			continue;
		}
		if (count > 0) offenders.push({ where, count });
	}
}

const inert = Object.keys(THE_MECHANISM).filter((name) => !excusing.has(name));
if (inert.length > 0) {
	console.error(
		'settings-headings: these are named as THE_MECHANISM and draw no heading: the file has gone\n' +
			`or the title moved:\n  ${inert.join('\n  ')}\nMove the exemption with the title.`
	);
	process.exit(1);
}

if (read < AT_LEAST) {
	console.error(
		`settings-headings: only ${read} components read under settings-ui and routes/settings; there ` +
			`should be at least ${AT_LEAST}.\n  The walk found nothing to check, which is not the same as nothing being wrong.`
	);
	process.exit(1);
}

const total = offenders.reduce((sum, one) => sum + one.count, 0);

const complaint = await ratchet('settings-headings', 'handwritten', total, {
	what: 'heading element(s) or heading style rule(s) written by hand on a settings screen',
	instead:
		"A group's heading is `SectionHeading` from '$lib/components/common/SectionHeading.svelte' (or a `SettingGroup`\n" +
		"    with a `heading`, which draws one). A section's title is the frame's: it is drawn from the\n" +
		"    section's entry in `settings-ui/sections.ts`, so a pane writes no title at all.",
	offenders: offenders
		.sort((a, b) => b.count - a.count)
		.slice(0, 12)
		.map((one) => `${one.count}x  ${one.where}`)
});

if (complaint) {
	console.error(`\n${complaint}\n`);
	process.exit(1);
}

console.log(
	`settings-headings: ${total} hand-written heading(s) across ${read} settings components (at the recorded number)`
);
