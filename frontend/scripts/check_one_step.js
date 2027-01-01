#!/usr/bin/env node

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = resolve(HERE, '..', 'src');

const HOME = resolve(SOURCE, 'lib', 'player', 'skip.ts');

const A_TEST = /\.(test|spec)\.(ts|js)$/;

const GENERATED = resolve(SOURCE, 'lib', 'generated');

function* walk(where) {
	for (const entry of readdirSync(where)) {
		const path = join(where, entry);
		if (statSync(path).isDirectory()) {
			yield* walk(path);
			continue;
		}
		if (path.endsWith('.ts') || path.endsWith('.svelte')) yield path;
	}
}

function theStep() {
	const declared = readFileSync(HOME, 'utf8').match(/export const SKIP_SECONDS = (\d+);/);
	if (!declared) {
		console.error(`\n${relative(SOURCE, HOME)} no longer declares SKIP_SECONDS as a number.`);
		console.error(
			'That is the one place the step is written down; this gate reads it from there.\n'
		);
		process.exit(1);
	}
	return Number(declared[1]);
}

const STEP = theStep();

const SAYS = [
	{
		what: 'the words on a step control',
		pattern: /\b(?:Back|Forward) (\d+) seconds\b/g,
		instead: `say ${STEP}, or change src/lib/player/skip.ts`
	},
	{
		what: 'the glyph drawn on a step control',
		pattern: /\b(?:replay|forward)_(\d+)\b/g,
		instead: `use the ${STEP}-second glyph, or change src/lib/player/skip.ts`
	}
];

const A_PRIVATE_COPY =
	/\b(?:const|let|var)\s+(SKIP_SECONDS|SEEK_SECONDS|STEP_SECONDS)\s*(?::\s*number\s*)?=\s*\d/;

const disagreeing = [];
const copies = [];

for (const path of walk(SOURCE)) {
	if (path === HOME || A_TEST.test(path) || path.startsWith(GENERATED)) continue;
	const lines = readFileSync(path, 'utf8').split('\n');
	lines.forEach((line, index) => {
		const where = `${relative(SOURCE, path)}:${index + 1}`;
		if (A_PRIVATE_COPY.test(line)) copies.push({ where, line: line.trim() });
		for (const surface of SAYS) {
			surface.pattern.lastIndex = 0;
			let hit;
			while ((hit = surface.pattern.exec(line)) !== null) {
				if (Number(hit[1]) !== STEP) {
					disagreeing.push({ where, line: line.trim(), said: Number(hit[1]), surface });
				}
			}
		}
	});
}

if (disagreeing.length > 0 || copies.length > 0) {
	console.error(`\nThe step through a clip is ${STEP} seconds and something disagrees:\n`);
	for (const one of disagreeing) {
		console.error(`  ${one.where}`);
		console.error(`    ${one.line}`);
		console.error(`    ^ ${one.surface.what} says ${one.said}. ${one.surface.instead}.\n`);
	}
	for (const one of copies) {
		console.error(`  ${one.where}`);
		console.error(`    ${one.line}`);
		console.error(
			`    ^ a second declaration of the step. Import SKIP_SECONDS from $lib/player/skip.\n`
		);
	}
	console.error(
		'One number decides how far a step goes; the words and the picture on the control have to\n' +
			'say the same thing. Nothing else compares them: both sides pass their own tests while\n' +
			'a button that moves ten seconds is labelled five.\n'
	);
	process.exit(1);
}

console.log(`one step: clean (${STEP} seconds, said the same way everywhere)`);
