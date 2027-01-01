import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = join(HERE, '..', 'src');

const READS = ['fetchSettingValues', 'fetchSettings'];

const FOLLOWS = ['onSettingsSaved', 'settingChanges'];

const EXCUSE = 'WHY NOT FOLLOWED:';

const THE_SOURCE = 'lib/settings-ui/settings.ts';

function imported(text) {
	const names = new Set();
	for (const [, inside] of text.matchAll(
		/import\s+(?:type\s+)?\{([^}]*)\}\s+from\s+['"][^'"]+['"]/g
	)) {
		for (const one of inside.split(',')) {
			const name = one
				.trim()
				.split(/\s+as\s+/)[0]
				.replace(/^type\s+/, '')
				.trim();
			if (name) names.add(name);
		}
	}
	return names;
}

async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const full = join(dir, entry.name);
		if (entry.isDirectory()) yield* walk(full);
		else if (/\.(ts|svelte)$/.test(entry.name)) yield full;
	}
}

const offenders = [];
const excused = [];

for await (const full of walk(SOURCE)) {
	const where = relative(SOURCE, full).split('\\').join('/');
	if (where === THE_SOURCE) continue;
	if (/\.(test|spec)\.ts$/.test(where)) continue;
	const text = await readFile(full, 'utf8');
	const brought = imported(text);
	if (!READS.some((name) => brought.has(name))) continue;
	if (FOLLOWS.some((name) => brought.has(name))) continue;

	const said = text.indexOf(EXCUSE);
	if (said !== -1) {
		const line = text
			.slice(said + EXCUSE.length)
			.split('\n')[0]
			.trim();
		excused.push(`${where}  ${line}`);
		continue;
	}
	offenders.push(where);
}

if (offenders.length > 0) {
	console.error(
		`\n${offenders.length} file(s) read a setting and are never told it moved.\n\n` +
			`  Instead: import \`onSettingsSaved\` if it outlives every screen, or watch\n` +
			`  \`settingChanges\` with \`whenChanged\` if it is a screen. If the thing that\n` +
			`  follows for it lives somewhere else, say so in the file:\n\n` +
			`      /* ${EXCUSE} <which file subscribes on its behalf, and why here cannot> */\n`
	);
	for (const line of offenders) console.error(`    ${line}`);
	process.exit(1);
}

if (excused.length > 0) {
	console.log(`\n${excused.length} file(s) say ${EXCUSE}`);
	for (const line of excused) console.log(`  ${line}`);
}

console.log(`Settings followed: every reader is told, ${excused.length} by something else.`);
