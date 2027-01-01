import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everyFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const PRIMITIVES = 'lib/components/common/';
const DRAWN_ON_PURPOSE = 'routes/design/';

const SITE_IS_THE_ANSWER = 'WHY NOT SHARED:';
const EXCUSES = /WHY NOT SHARED:\s*([a-z-]+):/g;

const TITLES = ['lib/components/shell/PageHeader.svelte', 'lib/settings-ui/SettingsTitle.svelte'];

const RATINGS = [
	'lib/components/common/RatingChip.svelte',
	'lib/components/common/RatingChoices.svelte'
];

function textOf(source) {
	const markup = source.replace(/<(script|style)\b[\s\S]*?<\/\1>/g, '');
	let text = '';
	let inTag = false;
	let depth = 0;
	for (let at = 0; at < markup.length; at += 1) {
		const one = markup[at];
		if (!inTag && one === '<' && /[a-zA-Z/]/.test(markup[at + 1] ?? '')) {
			inTag = true;
			depth = 0;
		}
		if (!inTag) text += one;
		else if (one === '{') depth += 1;
		else if (one === '}') depth -= 1;
		else if (one === '>' && depth === 0) inTag = false;
	}
	return text;
}

function printedRatings(source) {
	return [...textOf(source).matchAll(/\{\s*(?![#:/@])([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}/g)]
		.map((match) => match[1].replace(/\w+\([^()]*\)/g, ''))
		.filter((said) => /\brating\b(?!\s*(?:\?[^?.]|[=!<>]))/.test(said)).length;
}

const RULES = [
	{
		id: 'icon-letters',
		what: 'a hand-written strip of the icon letters',
		instead:
			"import { words } from '$lib/design/testing.svelte': words(node) is what a person reads",
		drawnBy: ['lib/design/testing.svelte.ts'],
		inTests: true,
		find: (source) => source.match(/\\u\{?E000\}?-/gi)?.length ?? 0
	},
	{
		id: 'rating',
		what: 'a rating printed as a number, which is stored out of ten',
		instead:
			"import RatingChip from '$lib/components/common/RatingChip.svelte': it draws the rating on the account's own scale",
		drawnBy: RATINGS,
		find: printedRatings
	},
	{
		id: 'button',
		what: 'a hand-rolled <button>',
		instead: "import Button from '$lib/components/common/Button.svelte'",
		find: (source) => source.match(/<button[\s>]/g)?.length ?? 0
	},
	{
		id: 'slider',
		what: 'a bare <input type="range">',
		instead: "import Slider from '$lib/components/common/Slider.svelte'",
		find: (source) => source.match(/type=["']range["']/g)?.length ?? 0
	},
	{
		id: 'quiet',
		what: 'a hand-declared .quiet rule',
		instead: 'the `.quiet` utility in app.css already dresses the class: delete the local rule',
		find: (source) => source.match(/^\s*\.quiet(?![\w-])[^{]*\{/gm)?.length ?? 0
	},
	{
		id: 'empty',
		what: 'a hand-declared empty, nothing, blank or waiting rule',
		instead:
			"import Empty from '$lib/components/common/Empty.svelte' (quiet, or busy for an operation in flight)",
		find: (source) =>
			source.match(/^\s*\.(empty|nothing|blank|waiting)(?![\w-])[^{]*\{/gm)?.length ?? 0
	},
	{
		id: 'empty-line',
		what: 'a bare <p> standing in for an empty state or an in-flight line',
		instead:
			'import Empty from \'$lib/components/common/Empty.svelte\'; a failure is Problem, a quiet sentence is class="quiet"',
		find: (source) => source.match(/<p class="(empty|nothing|blank|none|waiting)"/g)?.length ?? 0
	},
	{
		id: 'input',
		what: 'a bare <input>',
		instead:
			"TextInput, Checkbox, ChoiceGroup, ChooseFile or Slider from '$lib/components/common/', one of them is the box",
		find: (source) => source.match(/<input[\s>]/g)?.length ?? 0
	},
	{
		id: 'textarea',
		what: 'a bare <textarea>',
		instead: "import TextArea from '$lib/components/common/TextArea.svelte'",
		find: (source) => source.match(/<textarea[\s>]/g)?.length ?? 0
	},
	{
		id: 'heading',
		what: 'a hand-written heading element (<h1> to <h6>)',
		instead:
			"import SectionHeading from '$lib/components/common/SectionHeading.svelte' (over a group; `band` for a heading inside a page); PageHeader is a screen's title",
		drawnBy: TITLES,
		find: (source) => source.match(/<h[1-6][\s>]/g)?.length ?? 0
	},
	{
		id: 'card-wall',
		what: 'a wall of decision cards laid out by its own grid rule',
		instead:
			"import CardWall from '$lib/components/organize/CardWall.svelte': one wall, one column rule, whole rows",
		find: (source) =>
			/<DecisionCard\b/.test(source)
				? (source.match(/grid-template-columns:\s*repeat\(auto-fill/g)?.length ?? 0)
				: 0
	},
	{
		id: 'chip',
		what: 'a hand-declared .chip rule',
		instead: "import Chip from '$lib/components/common/Chip.svelte'",
		find: (source) => source.match(/^\s*\.chips?(?![\w-])[^{]*\{/gm)?.length ?? 0
	}
];

const counts = Object.fromEntries(RULES.map((rule) => [rule.id, 0]));
const offenders = Object.fromEntries(RULES.map((rule) => [rule.id, []]));
const excused = [];
const malformed = [];

for (const path of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	const where = fromSource(path);
	const aScreen =
		where.endsWith('.svelte') &&
		!where.startsWith(PRIMITIVES) &&
		!where.startsWith(DRAWN_ON_PURPOSE);
	const ofThisFile = RULES.filter((rule) => aScreen || rule.inTests);

	const source = await readFile(path, 'utf8');
	const excusedRules = new Set();
	if (aScreen && source.includes(SITE_IS_THE_ANSWER)) {
		const named = [...source.matchAll(EXCUSES)].map((one) => one[1]);
		const markers = source.split(SITE_IS_THE_ANSWER).length - 1;
		if (named.length !== markers || named.some((id) => !RULES.some((rule) => rule.id === id))) {
			malformed.push(where);
		}
		for (const id of named) {
			excusedRules.add(id);
			excused.push(`${where} (${id})`);
		}
	}
	const code = withoutComments(source);
	for (const rule of ofThisFile) {
		if (excusedRules.has(rule.id) || rule.drawnBy?.includes(where)) continue;
		const found = rule.find(code);
		if (found === 0) continue;
		counts[rule.id] += found;
		offenders[rule.id].push({ where, found });
	}
}

const complaints = [];

for (const where of TITLES) {
	const source = await readFile(join(SOURCE, where), 'utf8').catch(() => '');
	if (!/<h[1-6][\s>]/.test(withoutComments(source)))
		complaints.push(`${where} is named in TITLES and draws no heading: take it off the list.`);
}

if (malformed.length > 0) {
	complaints.push(
		`${malformed.length} file(s) carry a ${SITE_IS_THE_ANSWER} line that names no rule, or a rule this gate does not have.\n` +
			`    Write it as: ${SITE_IS_THE_ANSWER} <rule>: <the reason>, where <rule> is one of ${RULES.map((rule) => rule.id).join(', ')}.\n` +
			`    Which ones:\n${malformed.map((one) => `      ${one}`).join('\n')}`
	);
}

const excusedFell = await ratchet('handrolled', 'excused', excused.length, {
	what: 'a (file, rule) exemption written as WHY NOT SHARED',
	instead:
		'An exemption is for a surface that IS the control, an element the browser owns, or a test harness. Convert instead where you can.',
	offenders: excused
});
if (excusedFell) complaints.push(excusedFell);

for (const rule of RULES) {
	const worst = offenders[rule.id]
		.sort((a, b) => b.found - a.found)
		.slice(0, 8)
		.map((one) => `${one.found}x  ${one.where}`);
	const complaint = await ratchet('handrolled', rule.id, counts[rule.id], {
		what: rule.what,
		instead:
			`Use the shared component instead: ${rule.instead}\n` +
			`    If a shared component genuinely cannot express what is needed, EXTEND IT,\n` +
			`    in one place, for every caller, rather than working around it here.\n` +
			`    If the SITE element is genuinely the answer (a surface that is itself the\n` +
			`    control, an element whose behaviour the browser owns, a test-only harness), say\n` +
			`    so in the file, on one line, in this exact spelling, naming this rule:\n` +
			`      ${SITE_IS_THE_ANSWER} ${rule.id}: <the reason>`,
		offenders: worst
	});
	if (complaint) complaints.push(complaint);
}

if (complaints.length > 0) {
	console.error('\nHand-rolled copies of shared components.\n');
	for (const complaint of complaints) console.error(`  ${complaint}\n`);
	process.exit(1);
}

console.log(
	`hand-rolled: ${RULES.map((rule) => `${rule.id} ${counts[rule.id]}`).join(', ')} ` +
		`(at the recorded numbers); ${excused.length} (file, rule) exemption(s), recorded`
);
