import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everySvelteFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const PANES = join(SOURCE, 'lib', 'settings-ui');
const PRIMITIVES = [
	join(SOURCE, 'lib', 'components', 'common', 'LabelledRow.svelte'),
	join(SOURCE, 'lib', 'components', 'common', 'SectionHeading.svelte')
];

const NOT_A_PANE = {
	'lib/settings-ui/Appearance.svelte':
		'the sidebar list draws its divider as a row of its own, a line with a word on it, which IS the line between two halves of that list'
};

const AT_LEAST = 20;

const HAIRLINE_PROPERTY =
	/^(border-block-start|border-block-end|border-top|border-bottom|border-block)$/;

function drawsHairline(property, value) {
	return (
		HAIRLINE_PROPERTY.test(property) && /\bsolid\b/.test(value) && /(^|\s)(1px|thin)\b/.test(value)
	);
}

function clearsLine(value) {
	return /^(0|none|0px)\b/.test(value.trim());
}

export function declarationsOf(css) {
	const found = [];
	for (const rule of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
		const selector = rule[1].trim();
		for (const line of rule[2].split(';')) {
			const at = line.indexOf(':');
			if (at < 0) continue;
			const property = line.slice(0, at).trim();
			const value = line.slice(at + 1).trim();
			if (property) found.push({ selector, property, value });
		}
	}
	return found;
}

function selectorsIn(list) {
	const parts = [];
	let depth = 0;
	let from = 0;
	for (let at = 0; at < list.length; at += 1) {
		if (list[at] === '(') depth += 1;
		else if (list[at] === ')') depth -= 1;
		else if (list[at] === ',' && depth === 0) {
			parts.push(list.slice(from, at).trim());
			from = at + 1;
		}
	}
	parts.push(list.slice(from).trim());
	return parts;
}

export function allowed(declaration, all) {
	const { selector, property } = declaration;
	for (const one of selectorsIn(selector)) {
		const table = /(^|[\s>])(th|td)(\[[^\]]*\])?(:[\w-]+(\([^)]*\))?)*$/.test(one);
		if (table) continue;
		const between = /[+~]/.test(one);
		const start = /(block-start|top)$/.test(property);
		if (start && between) continue;
		if (!start && property !== 'border-block') {
			const last = all.some(
				(other) =>
					/:last-(child|of-type)/.test(other.selector) &&
					other.selector.replace(/:last-(child|of-type)/g, '').trim() === one &&
					(other.property === property || other.property === 'border') &&
					clearsLine(other.value)
			);
			if (last) continue;
		}
		return null;
	}
	return 'ok';
}

const KNOWN = [
	['.row { border-block-end: 1px solid var(--sift-line); }', 1],
	['.row { border-top: 1px solid red; }', 1],
	[':global(.ruled-row) + .row { border-block-start: 1px solid var(--sift-line); }', 0],
	[
		':global(:is(.a, :has(> .a))) + .row, :global(:is(.a, .b) + *) > .row { border-top: 1px solid x; }',
		0
	],
	[':global(:is(.a, .b)) .row { border-block-start: 1px solid x; }', 1],
	['li { border-block-end: 1px solid x; } li:last-child { border-block-end: 0; }', 0],
	['th, td { border-bottom: 1px solid x; }', 0],
	['.box { border: 1px solid x; }', 0],
	['@media (min-width: 1px) { .row { border-bottom: 1px solid x; } }', 1],
	['.row { border-block-end: 2px solid x; }', 0]
];
for (const [css, want] of KNOWN) {
	const all = declarationsOf(css);
	const got = all.filter((one) => drawsHairline(one.property, one.value) && !allowed(one, all));
	if (got.length !== want) {
		console.error(
			`check_row_lines: the reading found ${got.length} fault(s) in ${css}, not ${want}.`
		);
		process.exit(2);
	}
}

const files = [...(await everySvelteFile(PANES)), ...PRIMITIVES];
const faults = [];
const excusing = new Set();
let read = 0;

for (const path of files) {
	read += 1;
	const source = await readFile(path, 'utf8');
	const where = fromSource(path);
	const style = source.match(/<style[^>]*>([\s\S]*?)<\/style>/)?.[1];
	if (!style) continue;
	const all = declarationsOf(withoutComments(style));
	const lines = all.filter((one) => drawsHairline(one.property, one.value) && !allowed(one, all));
	if (lines.length === 0) continue;
	if (where in NOT_A_PANE) {
		excusing.add(where);
		continue;
	}
	for (const one of lines)
		faults.push(`${where}: ${one.selector} { ${one.property}: ${one.value} }`);
}

const inert = Object.keys(NOT_A_PANE).filter((name) => !excusing.has(name));
if (inert.length > 0) {
	console.error(
		'check_row_lines: these are named in NOT_A_PANE and excuse nothing (the file has gone, or it\n' +
			`draws no line this gate refuses):\n  ${inert.join('\n  ')}\n\nRemove them.`
	);
	process.exit(1);
}

if (read < AT_LEAST) {
	console.error(
		`check_row_lines: only ${read} components were read, and there should be at least ${AT_LEAST}.\n` +
			'The walk found nothing to check, which is not the same as nothing being wrong.'
	);
	process.exit(1);
}

if (faults.length > 0) {
	console.error(
		`\nA line on a settings pane that is not drawn between two rows (${faults.length}):\n\n  ` +
			faults.join('\n  ') +
			'\n\n  A row draws its line on its START edge under a sibling combinator\n' +
			'  (`:global(.ruled-row) + .row`), so the first row of a group draws none and its last\n' +
			"  row leaves nothing under itself. The group heading's hairline is the only line between\n" +
			'  two groups: use `SettingGroup` or `SectionHeading` rather than a border of your own.\n'
	);
	process.exit(1);
}

console.log(`row lines: ${read} components read, every line is drawn between two rows`);
