import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = join(HERE, '..', 'src');

async function everySvelteFile(dir) {
	const found = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
		const full = join(dir, entry.name);
		if (entry.isDirectory()) found.push(...(await everySvelteFile(full)));
		else if (entry.name.endsWith('.svelte')) found.push(full);
	}
	return found;
}

function words(text) {
	return text.match(/[A-Za-z][\w-]*/g) ?? [];
}

function tagsIn(markup) {
	const found = [];
	const NAME = /<([A-Za-z][\w.:-]*)/g;
	for (const start of markup.matchAll(NAME)) {
		let at = start.index + start[0].length;
		let quote = null;
		let depth = 0;
		while (at < markup.length) {
			const ch = markup[at];
			if (quote !== null) {
				if (ch === quote) quote = null;
			} else if (ch === '"' || ch === "'") {
				quote = ch;
			} else if (ch === '{') {
				depth += 1;
			} else if (ch === '}') {
				depth = Math.max(0, depth - 1);
			} else if (ch === '>' && depth === 0) {
				break;
			}
			at += 1;
		}
		found.push({ name: start[1], attrs: markup.slice(start.index + start[0].length, at) });
	}
	return found;
}

const problems = [];
let scanned = 0;

for (const path of await everySvelteFile(SOURCE)) {
	const where = relative(SOURCE, path).replaceAll('\\', '/');
	const body = await readFile(path, 'utf8');

	const opens = body.indexOf('<style>');
	if (opens === -1) continue;
	scanned += 1;

	const afterScript = body.lastIndexOf('</script>');
	const markup = body
		.slice(afterScript === -1 ? 0 : afterScript, opens)
		.replace(/<!--[\s\S]*?-->/g, '');
	const style = body.slice(opens).replace(/\/\*[\s\S]*?\*\//g, '');

	const handed = new Set();
	const plain = new Set();
	for (const tag of tagsIn(markup)) {
		const into = /^[A-Z]/.test(tag.name) && !tag.name.startsWith('svelte:') ? handed : plain;
		for (const attr of tag.attrs.matchAll(/\sclass=(?:"([^"]*)"|\{([^}]*)\})/g)) {
			for (const word of words(attr[1] ?? attr[2] ?? '')) into.add(word);
		}
	}
	for (const match of markup.matchAll(/class:([A-Za-z][\w-]*)/g)) plain.add(match[1]);
	if (handed.size === 0) continue;

	const scoped = style.replace(/:global\([^)]*\)/g, ' ');

	const unreachable = [...handed]
		.filter((one) => !plain.has(one))
		.filter((one) => new RegExp(`\\.${one}(?![\\w-])`).test(scoped));

	if (unreachable.length > 0) problems.push({ where, unreachable });
}

if (scanned < 80) {
	console.error(
		`\nhanded-class: only ${scanned} components with a stylesheet found under src/.\n` +
			`  That is too few to be right: the tree moved, or this check is reading the wrong one.\n`
	);
	process.exit(1);
}

if (problems.length > 0) {
	console.error('\nA scoped rule for a class handed to a component. It reaches nothing.\n');
	console.error(
		"  The class lands on an element compiled in the COMPONENT's file, carrying that file's\n" +
			"  scope hash rather than this one's, so a scoped selector here can never match it. The\n" +
			'  rule is not dead (the dead-CSS check can see the class in the markup and believes it):\n' +
			'  it is simply unreachable, and the control is drawn without whatever it said.\n\n' +
			'  Wrap the selector: `.parent :global(.thing) { ... }`, scoped under something in THIS\n' +
			'  file so it stays a rule about this screen rather than about every `.thing` in the app.\n'
	);
	for (const one of problems) {
		console.error(`    ${one.where}`);
		for (const name of one.unreachable) console.error(`      .${name}`);
	}
	console.error('');
	process.exit(1);
}

console.log(
	`handed-class: ${scanned} components checked; every class handed to a component is either ` +
		`dressed globally or not dressed here`
);
