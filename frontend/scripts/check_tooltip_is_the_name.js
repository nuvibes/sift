#!/usr/bin/env node
import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = join(HERE, '..', 'src');

async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const full = join(dir, entry.name);
		if (entry.isDirectory()) yield* walk(full);
		else if (entry.name.endsWith('.svelte')) yield full;
	}
}

const TOOLTIP = /<Tooltip\b[^>]*?\blabel="([^"]*)"/g;
const ANY_TOOLTIP = /<Tooltip\b[^>]*?>/g;
const ARIA = /\baria-label="([^"]*)"/;
const CLOSES = '</Tooltip>';

const OPERABLE_ELEMENT =
	/<(button|a|input|select|textarea|label|Button|Pressable|Switch|Select|NumberInput|ChooseFile|RowMenu|ContextMenu|DropdownMenu)\b/;
const HANDLER = /\bon[a-z]+\s*=/;
const REACHABLE = /\btabindex\s*=\s*"?\{?\s*0/;

function operable(markup) {
	if (OPERABLE_ELEMENT.test(markup)) return 'an element somebody can operate';
	if (HANDLER.test(markup)) return 'an event handler';
	if (REACHABLE.test(markup)) return 'a tabindex that puts it in the tab order';
	return null;
}

for (const control of [
	'<button type="button">Press</button>',
	'<a href="/browse">Go</a>',
	'<input type="text" />',
	'<Button onclick={go}>Go</Button>',
	'<Pressable class="name">Named</Pressable>',
	'<FilterChip onremove={() => drop(part)} values={values} />',
	'<div tabindex="0">Focusable</div>'
]) {
	if (!operable(control)) {
		console.error(`The operable-markup detector no longer fires on: ${control}`);
		process.exit(1);
	}
}
for (const description of [
	'<FilterChip field={part.field} values={part.values} all={part.all} />',
	'<span class="swatch" style="background: {colour}"></span>',
	'<p>Only this account can see it.</p>'
]) {
	if (operable(description)) {
		console.error(`The operable-markup detector fires on plain description: ${description}`);
		process.exit(1);
	}
}

function snippetBody(text, name) {
	const opens = new RegExp(`\\{#snippet\\s+${name}\\s*\\(`, 'g');
	const found = opens.exec(text);
	if (!found) return null;
	let at = found.index + found[0].length;
	let depth = 1;
	while (depth > 0) {
		const nextOpen = text.indexOf('{#snippet', at);
		const nextClose = text.indexOf('{/snippet}', at);
		if (nextClose === -1) return text.slice(found.index);
		if (nextOpen !== -1 && nextOpen < nextClose) {
			depth += 1;
			at = nextOpen + '{#snippet'.length;
			continue;
		}
		depth -= 1;
		if (depth === 0) return text.slice(found.index, nextClose);
		at = nextClose + '{/snippet}'.length;
	}
	return null;
}

const complaints = [];

const AT_LEAST = 10;
let compared = 0;

const operated = [];
let details = 0;

for await (const full of walk(SOURCE)) {
	const where = relative(SOURCE, full).split('\\').join('/');
	const text = await readFile(full, 'utf8');
	for (const found of text.matchAll(ANY_TOOLTIP)) {
		const after = text.slice(found.index + found[0].length);
		const end = after.indexOf(CLOSES);
		const inside = end === -1 ? after : after.slice(0, end);
		const handed = /\bdetail=\{([A-Za-z_$][\w$]*)\}/.exec(found[0]);
		const body = handed ? snippetBody(text, handed[1]) : snippetBody(inside, 'detail');
		if (body !== null) {
			details += 1;
			const wrong = operable(body);
			if (wrong) {
				const line = text.slice(0, found.index).split('\n').length;
				operated.push(`src/${where}:${line}: the detail snippet contains ${wrong}`);
			}
		}
	}

	for (const found of text.matchAll(TOOLTIP)) {
		const after = text.slice(found.index + found[0].length);
		const end = after.indexOf(CLOSES);
		const inside = end === -1 ? after : after.slice(0, end);
		const named = ARIA.exec(inside);
		if (!named) continue;
		const shown = found[1].trim();
		const announced = named[1].trim();
		if (!shown || !announced) continue;
		if (shown.includes('{') || announced.includes('{')) continue;
		compared += 1;
		if (announced.toLowerCase().includes(shown.toLowerCase())) continue;
		const line = text.slice(0, found.index).split('\n').length;
		complaints.push(
			`src/${where}:${line}\n` + `    on screen : ${shown}\n` + `    announced : ${announced}`
		);
	}
}

if (complaints.length > 0) {
	console.error(
		'A tooltip is the visible label of the control it wraps, so the accessible name has to\n' +
			'contain it (WCAG 2.5.3). These say two different things, so somebody reading the screen\n' +
			'and somebody hearing it cannot name the same button:\n'
	);
	for (const one of complaints) console.error(one + '\n');
	console.error(
		"Fix by making the tooltip the control's NAME and letting the accessible name add whatever\n" +
			'tells it apart from its neighbours: "Filter", announced as "Filter"; "Hear only this",\n' +
			'announced as "Hear only cell 3".'
	);
	process.exit(1);
}

if (operated.length > 0) {
	console.error(
		'A tooltip is portalled, is not focusable, and vanishes when the pointer leaves the control\n' +
			'it belongs to, so anything operable drawn inside one is a control nobody can reach with a\n' +
			'keyboard and most people cannot reach with a mouse. These carry one:\n'
	);
	for (const one of operated) console.error('  ' + one);
	console.error(
		'\nA `detail` snippet is DESCRIPTION ONLY: chips, marks, a swatch. If somebody has to be able\n' +
			'to press it, it belongs on the control the tooltip is attached to, or in a popover.'
	);
	process.exit(1);
}

if (details < 1) {
	console.error(
		'No tooltip `detail` snippet was found anywhere, so the operable rule judged nothing.\n' +
			'Either the snippet scan has stopped matching what it is aimed at, or the last `detail`\n' +
			'in the tree has gone, in which case delete this floor deliberately.'
	);
	process.exit(1);
}

if (compared < AT_LEAST) {
	console.error(
		`Only ${compared} tooltip/name pairs were found, and there should be at least ${AT_LEAST}.\n` +
			'Nothing was compared, so a clean report here would mean nothing. The walk or one of the\n' +
			'two patterns has stopped matching what it is aimed at.'
	);
	process.exit(1);
}

console.log(
	`every plain tooltip is contained in the name it announces (${compared} checked), and no\n` +
		`tooltip detail can be operated (${details} checked)`
);
