import { readdir, readFile, writeFile } from 'node:fs/promises';
import { join, relative } from 'node:path';

import { addFile, asRecord, compareShape, emptyShape, looseImports } from './lib/code-shape.js';
import { BASELINES, everyFile, FRONTEND, RATCHET_FELL, recording, SOURCE } from './lib/tree.js';

const REPO = join(FRONTEND, '..');
const GATE = 'code-shape';
const A_TEST = /\.(test|spec)\.(ts|svelte|js|mjs|cjs)$/;
const AT_LEAST = 1000;

const JS = ['.js', '.mjs', '.cjs'];
const trees = [
	{ dir: SOURCE, extensions: ['.svelte', '.ts', ...JS], tests: false },
	{ dir: join(FRONTEND, 'e2e'), extensions: ['.ts', ...JS], tests: true },
	{ dir: join(FRONTEND, 'scripts'), extensions: JS, tests: false },
	{ dir: join(REPO, 'desktop', 'src'), extensions: ['.ts', ...JS], tests: false },
	{ dir: join(REPO, 'desktop', 'test'), extensions: ['.ts', ...JS], tests: true },
	{ dir: join(REPO, 'desktop', 'scripts'), extensions: JS, tests: false }
];

const COMPONENTS = 'frontend/src/lib/components/';

const atTop = await readdir(join(SOURCE, 'lib'), { withFileTypes: true });
const folders = new Set(atTop.filter((entry) => entry.isDirectory()).map((entry) => entry.name));

const shape = emptyShape();
/** @type {string[]} */
const loose = [];
let read = 0;
for (const { dir, extensions, tests } of trees) {
	for (const path of await everyFile(dir, extensions)) {
		const where = relative(REPO, path).replaceAll('\\', '/');
		const name = where.split('/').pop() ?? '';
		if (where.startsWith('frontend/src/routes/design/') || name.endsWith('.d.ts')) continue;
		const text = await readFile(path, 'utf8');
		addFile(shape, where, text, tests || A_TEST.test(name));
		if (where.startsWith(COMPONENTS))
			for (const specifier of looseImports(where.slice('frontend/src/lib/'.length), text, folders))
				loose.push(`${where}: ${specifier}`);
		read += 1;
	}
}

const libTopLevel = atTop.filter((entry) => entry.isFile()).length;

if (read < AT_LEAST) {
	console.error(`code-shape: only ${read} files read; the walk has stopped finding them.`);
	process.exit(1);
}

if (loose.length > 0) {
	console.error(
		'\ncode-shape: a component imports a file at the top of src/lib. Every module there lives in' +
			' the folder for its area; import it from there:\n  ' +
			loose.join('\n  ')
	);
	process.exit(1);
}

const all = JSON.parse(await readFile(BASELINES, 'utf8'));
if (!(GATE in all)) {
	if (!recording()) {
		console.error('code-shape: nothing recorded. Run: node scripts/check_code_shape.js --record');
		process.exit(1);
	}
	all[GATE] = asRecord(shape, libTopLevel);
	await writeFile(BASELINES, `${JSON.stringify(all, null, '\t')}\n`, 'utf8');
	console.log(`code-shape: first record written to scripts/gate-baselines.json.`);
	process.exit(0);
}
const { rose, added, fell } = compareShape(all[GATE] ?? {}, shape, libTopLevel);

if (rose.length > 0 || added.length > 0) {
	console.error(
		'\ncode-shape: over its line and past what is recorded, or new and over the line. Shorten it,' +
			' or move it into a folder:\n  ' +
			[...rose, ...added].join('\n  ')
	);
	process.exit(1);
}

if (fell.length > 0) {
	if (!recording()) {
		console.error(
			`\n${RATCHET_FELL} code-shape: record it so the progress cannot be given back:` +
				' node scripts/check_code_shape.js --record\n  ' +
				fell.join('\n  ')
		);
		process.exit(1);
	}
	all[GATE] = asRecord(shape, libTopLevel);
	await writeFile(BASELINES, `${JSON.stringify(all, null, '\t')}\n`, 'utf8');
	console.log(`code-shape: recorded ${fell.length} change(s) in scripts/gate-baselines.json.`);
}
