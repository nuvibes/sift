import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const DRAWN_ON_PURPOSE = 'routes/design/';

const NO_HOVER_HERE = 'WHY NO HOVER:';

function styleBlocks(source) {
	const code = withoutComments(source, { markup: false, line: false });
	return [...code.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((match) => match[1]);
}

function hoverRules(block) {
	const found = [];
	for (const match of block.matchAll(/([^{}]*:hover[^{}]*)\{([^{}]*)\}/g)) {
		found.push({ selector: match[1].trim(), body: match[2] });
	}
	return found;
}

const INSTANT_BY_NATURE = new Set([
	'text-decoration',
	'text-decoration-line',
	'text-decoration-style',
	'text-underline-offset'
]);

function underlinedAtRest(block, selector) {
	const base = selector.split(',')[0].split(':')[0].trim();
	if (base.length === 0) return false;
	for (const match of block.matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
		const [, where, body] = match;
		if (where.includes(':hover')) continue;
		if (!where.includes(base)) continue;
		if (/text-decoration:\s*underline/.test(body)) return true;
	}
	return false;
}

function properties(body) {
	return body
		.split(';')
		.map((line) => line.split(':')[0].trim())
		.filter((name) => name.length > 0 && !name.startsWith('/'));
}

const counts = { snap: 0, ink: 0 };
const offenders = { snap: [], ink: [] };
const excused = [];

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	if (where.startsWith(DRAWN_ON_PURPOSE)) continue;

	const source = await readFile(path, 'utf8');
	if (source.includes(NO_HOVER_HERE)) {
		excused.push(where);
		continue;
	}

	for (const block of styleBlocks(source)) {
		const rules = hoverRules(block);
		if (rules.length === 0) continue;

		const animatable = rules.filter((rule) => {
			const names = properties(rule.body);
			return names.length > 0 && !names.every((name) => INSTANT_BY_NATURE.has(name));
		});
		if (animatable.length > 0 && !block.includes('transition') && !block.includes('animation')) {
			counts.snap += 1;
			offenders.snap.push(where);
		}

		for (const rule of rules) {
			const descendant = rule.selector
				.split(',')
				.some((one) => /:hover[^,]*?[\s>+~]+[^\s>+~,][^,]*/.test(one));
			if (descendant) continue;
			if (rule.selector.includes(':global(')) continue;
			if (underlinedAtRest(block, rule.selector)) continue;
			const names = properties(rule.body);
			if (names.length > 0 && names.every((name) => name === 'color')) {
				counts.ink += 1;
				offenders.ink.push(`${where}  ${rule.selector}`);
			}
		}
	}
}

const WHAT = {
	snap: {
		says: 'file(s) whose hover states are not animated',
		instead:
			'Instead: add `transition: <property> var(--dur-instant) var(--ease);` to the resting rule'
	},
	ink: {
		says: 'hover(s) that change the ink and nothing else',
		instead: 'Instead: step the surface too, or underline it where there is no surface to step'
	}
};

const complaints = [];
for (const id of Object.keys(counts)) {
	const complaint = await ratchet('hover', id, counts[id], {
		what: WHAT[id].says,
		instead: WHAT[id].instead,
		offenders: offenders[id],
		script: 'check_hover_answers.js'
	});
	if (complaint) complaints.push(complaint);
}

for (const complaint of complaints) console.error(`\n  ${complaint}\n`);

if (excused.length > 0) {
	console.log(`\n${excused.length} file(s) say WHY NO HOVER:`);
	for (const line of excused) console.log(`  ${line}`);
}

if (complaints.length > 0) process.exit(1);
console.log(`Hover answers: ${counts.snap} unanimated file(s), ${counts.ink} ink-only rule(s).`);
