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

function lineAt(body, offset) {
	return body.slice(0, offset).split('\n').length;
}

const problems = [];
let scanned = 0;

for (const path of [...(await everySvelteFile(SOURCE))].sort()) {
	const where = relative(SOURCE, path).replaceAll('\\', '/');
	const body = await readFile(path, 'utf8');

	const opens = body.indexOf('<style>');
	if (opens === -1) continue;
	scanned += 1;

	const style = body.slice(opens);

	let at = 0;
	while (at < style.length) {
		const start = style.indexOf('/*', at);
		if (start === -1) {
			const orphan = style.indexOf('*/', at);
			if (orphan !== -1) {
				problems.push({
					where,
					line: lineAt(body, opens + orphan),
					what: 'a terminator that closes nothing: a comment above it ended early',
					text: style.slice(orphan, orphan + 72).split('\n')[0]
				});
			}
			break;
		}
		const orphan = style.slice(at, start).indexOf('*/');
		if (orphan !== -1) {
			problems.push({
				where,
				line: lineAt(body, opens + at + orphan),
				what: 'a terminator that closes nothing: a comment above it ended early',
				text: style.slice(at + orphan, at + orphan + 72).split('\n')[0]
			});
		}
		const end = style.indexOf('*/', start + 2);
		if (end === -1) {
			problems.push({
				where,
				line: lineAt(body, opens + start),
				what: 'never closed',
				text: style.slice(start, start + 72).split('\n')[0]
			});
			break;
		}
		const nested = style.indexOf('/*', start + 2);
		if (nested !== -1 && nested < end) {
			problems.push({
				where,
				line: lineAt(body, opens + nested),
				what: 'opened inside a comment: the one before it lost its terminator',
				text: style.slice(nested, nested + 72).split('\n')[0]
			});
		}
		at = end + 2;
	}
}

if (scanned < 80) {
	console.error(
		`\ncss-comments: only ${scanned} components with a stylesheet found under src/.\n` +
			`  That is too few to be right: the tree moved, or this check is reading the wrong one.\n`
	);
	process.exit(1);
}

if (problems.length > 0) {
	console.error('\nA comment in a stylesheet that does not close where it looks like it closes.\n');
	console.error(
		'  CSS comments do not nest: `/*` runs to the FIRST `*/`, so a missing terminator swallows\n' +
			'  every rule after it until the next one, silently, and with nothing left for the\n' +
			'  dead-CSS or styled checks to see, because a rule inside a comment is not a rule.\n\n' +
			'  Close the comment where it was meant to end.\n'
	);
	for (const one of problems) {
		console.error(`    ${one.where}:${one.line}  ${one.what}`);
		console.error(`      ${one.text}`);
	}
	console.error('');
	process.exit(1);
}

console.log(`css-comments: ${scanned} stylesheets checked; every comment closes where it opens`);
