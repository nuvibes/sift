import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const SRC = join(root, 'src');

const GENERATED = join(SRC, 'lib/generated');
const LOOKS_AT = new Set(['.svelte', '.css', '.ts', '.js']);

const TOKEN_FILE = join(SRC, 'app.css');

const measuresRatherThanRenders = (path) => path.endsWith('.test.ts');

const THEME_ATTRIBUTES = /\[data-(?:base|accent|face)[^\]]*\]/i;

const PATTERNS = [
	{
		test: /prefers-color-scheme\s*:\s*light/i,
		why: 'a light-theme branch',
		anywhere: true
	},
	{
		test: /\[data-theme[^\]]*\]|(?:^|[\s,{>~+])\.(?:light|theme-light|light-mode)\b/i,
		why: 'a theme selector',
		anywhere: true
	},
	{
		test: THEME_ATTRIBUTES,
		why: 'a component branching on the theme instead of reading a token',
		anywhere: false
	}
];

async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (path.startsWith(GENERATED)) continue;
		if (entry.isDirectory()) yield* walk(path);
		else yield path;
	}
}

const offences = [];
let looked = 0;

for await (const path of walk(SRC)) {
	if (![...LOOKS_AT].some((ext) => path.endsWith(ext))) continue;
	looked += 1;

	const text = await readFile(path, 'utf8');
	const isTokenFile = path === TOKEN_FILE;
	for (const [index, line] of text.split('\n').entries()) {
		for (const { test, why, anywhere } of PATTERNS) {
			if (!anywhere && (isTokenFile || measuresRatherThanRenders(path))) continue;
			if (test.test(line)) {
				offences.push(`${relative(root, path)}:${index + 1}  ${why}  ${line.trim()}`);
			}
		}
	}
}

if (looked === 0) {
	console.error('check_dark_only: found no files to read. The path it walks has moved.');
	process.exit(2);
}

if (offences.length > 0) {
	console.error('A theme is being decided somewhere other than the token layer:\n');
	for (const offence of offences) console.error(`  ${offence}`);
	console.error(
		'\nEvery theme Sift ships is dark, and no component knows which one is on. A base, an accent ' +
			'or a pairing is a set of values in src/app.css that the semantic tokens are pointed at; a ' +
			'rule keyed on [data-base] in a component is that component forking, and the corner nobody ' +
			'looked at in the other eleven combinations is the one that comes out wrong. A light theme ' +
			'is meant to be possible later, authored the same way, which is what makes it possible.'
	);
	process.exit(1);
}

console.log(`ok   every theme dark and decided in one file, ${looked} files checked`);
