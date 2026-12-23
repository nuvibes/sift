#!/usr/bin/env node
/*
 * Nothing in the client works a size out itself: `size` in `src/lib/library/facts.ts` says every one.
 *
 * `check_one_facts_definition.js` refuses a second table of units. This refuses the arithmetic: a
 * division by 1024 twice or more, or by a million or more. `DIVIDED` holds what is left, counted
 * per file, each with its reason: a count that falls has to be lowered here.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = resolve(HERE, '..', 'src');
const DEFINITION = 'lib/library/facts.ts';
const A_TEST = /\.(test|spec)\.(ts|js)$|\.test\.svelte$/;

/** @type {Record<string, [number, string]>} */
const DIVIDED = {
	'lib/diagnosis/recording.svelte.ts': [1, 'a rate, in MB/s'],
	'lib/player/facts.ts': [1, 'a rate, in Mbps'],
	'lib/settings-ui/ApplicationLog.svelte': [1, 'a log file, still to say with `size`'],
	'lib/settings-ui/GraphicsCard.svelte': [2, 'a download and its room, still to say with `size`'],
	'lib/settings-ui/Performance.svelte': [1, "a machine's memory, sold in whole 1024s"],
	'routes/downloads/row-words.ts': [4, 'a transfer, still to say with `size`']
};

const MILLION = String.raw`(?:1(?:_?000){2,}|1e(?:6|9|12))\b`;
const TWICE = String.raw`1024\s*(?:\*\s*1024|\*\*\s*[2-5])`;
const BY_HAND = new RegExp(
	String.raw`\/\s*(?:${MILLION}|\(\s*${TWICE}|1_048_576\b|1048576\b|1024\s*\/\s*1024\b)`,
	'g'
);

/** How many sizes a source works out itself, comments left out. @param {string} source */
export function sizesDivided(source) {
	const code = source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '$1');
	return [...code.matchAll(BY_HAND)].length;
}

/** @param {string} where @returns {Generator<string>} */
function* walk(where) {
	for (const entry of readdirSync(where)) {
		const path = join(where, entry);
		if (statSync(path).isDirectory()) yield* walk(path);
		else if (/\.(ts|svelte)$/.test(path) && !A_TEST.test(path)) yield path;
	}
}

function main() {
	const wrong = [];
	const seen = new Set();
	for (const path of walk(SOURCE)) {
		const name = relative(SOURCE, path).replaceAll('\\', '/');
		if (name === DEFINITION) continue;
		const found = sizesDivided(readFileSync(path, 'utf8'));
		const allowed = DIVIDED[name]?.[0] ?? 0;
		if (name in DIVIDED) seen.add(name);
		if (found > allowed) wrong.push(`${name}: ${found} worked out here, ${allowed} allowed`);
		if (found < allowed) wrong.push(`${name}: ${found} left, so lower its count in DIVIDED`);
	}
	for (const name of Object.keys(DIVIDED)) {
		if (!seen.has(name)) wrong.push(`${name}: in DIVIDED and no longer there`);
	}
	if (wrong.length > 0) {
		console.error(
			`\nA size is worked out by hand:\n\n  ${wrong.join('\n  ')}\n\n` +
				"Say it with `size` from '$lib/library/facts'.\n"
		);
		process.exit(1);
	}
	console.log('one size: clean');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
