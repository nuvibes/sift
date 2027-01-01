import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everySvelteFile, fromSource, ratchet, SOURCE } from './lib/tree.js';

const DRESSED_BY = /DRESSED BY:([^\n]*)/g;

const DRESSED_ELSEWHERE = new Set([
	'frame-body',
	'main-scroll',
	'add-scroll',
	'bare',
	'entity-fields-sheet',
	'pick-sheet',
	'share-sheet',
	'add-sheet',
	'folder-sheet',
	'menu-wrap'
]);

const appWide = new Set(
	[
		...(await readFile(join(SOURCE, 'app.css'), 'utf8'))
			.replace(/\/\*[\s\S]*?\*\//g, '')
			.matchAll(/\.([A-Za-z][\w-]*)/g)
	].map((one) => one[1])
);

const problems = [];
let scanned = 0;

for (const path of await everySvelteFile(SOURCE)) {
	const where = fromSource(path);
	const body = await readFile(path, 'utf8');

	const opens = body.indexOf('<style>');
	if (opens === -1) continue;
	scanned += 1;

	const afterScript = body.lastIndexOf('</script>');
	const markup = body
		.slice(afterScript === -1 ? 0 : afterScript, opens)
		.replace(/<!--[\s\S]*?-->/g, '');
	const style = body.slice(opens).replace(/\/\*[\s\S]*?\*\//g, '');

	const RUNTIME = '\u0000';
	const used = new Set();
	for (const match of markup.matchAll(/\sclass="([^"]*)"/g)) {
		for (const one of match[1].replace(/\{[^}]*\}/g, RUNTIME).split(/\s+/)) {
			if (one && !one.includes(RUNTIME)) used.add(one);
		}
	}
	for (const match of markup.matchAll(/class:([A-Za-z][\w-]*)/g)) used.add(match[1]);

	const declared = new Set([...style.matchAll(/\.([A-Za-z][\w-]*)/g)].map((one) => one[1]));

	const byTheParent = new Set();
	for (const line of body.matchAll(DRESSED_BY)) {
		for (const named of line[1].matchAll(/\.([A-Za-z][\w-]*)/g)) byTheParent.add(named[1]);
	}

	const bare = [...used].filter(
		(one) =>
			!declared.has(one) &&
			!appWide.has(one) &&
			!DRESSED_ELSEWHERE.has(one) &&
			!byTheParent.has(one)
	);
	if (bare.length > 0) problems.push({ where, bare });
}

if (scanned < 80) {
	console.error(
		`\nstyled: only ${scanned} components with a stylesheet found under src/.\n` +
			`  That is too few to be right: the tree moved, or this gate is reading the wrong one.\n`
	);
	process.exit(1);
}

const total = problems.reduce((count, one) => count + one.bare.length, 0);

const offenders = [];
for (const one of problems) {
	offenders.push(one.where);
	for (const name of one.bare) offenders.push(`  .${name}`);
}

const complaint = await ratchet('styled', 'unstyled', total, {
	what: 'class(es) in the markup with no rule anywhere in the file',
	instead:
		'The dead-CSS gate catches a rule that reaches no element. This is the other way round,\n' +
		'    and it looks like nothing: the markup names a class, the stylesheet is full of other\n' +
		'    rules, and the thing ships as a bare <div> with no gap and no alignment, past every\n' +
		'    other gate and test.\n\n' +
		'    Write the rule. If a PARENT dresses it with `:global` (which is how a component styles\n' +
		'    a snippet its caller wrote), say so in the file, on one line, in this exact spelling,\n' +
		'    naming the class and which component dresses it:\n' +
		'        DRESSED BY: .name (LabelledRow styles the label snippet its caller writes)\n' +
		'    If it is handed IN as a prop to a component that styles it, add it to DRESSED_ELSEWHERE.',
	offenders
});

if (complaint) {
	console.error('\nA class in the markup with no rule anywhere in the file.\n');
	console.error(`  ${complaint}\n`);
	process.exit(1);
}

console.log(
	`styled: ${scanned} components with a stylesheet; ${total} classes in them have no rule ` +
		`(at the recorded number)`
);
