import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = join(HERE, '..', 'src');

const KEYED = /\{#each\s+([\s\S]*?)\s+as\s+([^(]*?)\s*\(([\s\S]*?)\)\}/g;

async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const full = join(dir, entry.name);
		if (entry.isDirectory()) yield* walk(full);
		else if (entry.name.endsWith('.svelte')) yield full;
	}
}

const offenders = [];
let keyed = 0;

for await (const full of walk(SOURCE)) {
	const where = relative(SOURCE, full).split('\\').join('/');
	const text = await readFile(full, 'utf8');
	for (const [, , binding, key] of text.matchAll(KEYED)) {
		keyed += 1;
		if (!key.includes('??')) continue;
		const index = binding.includes(',') ? binding.split(',')[1].trim() : null;
		if (index && new RegExp(`\\b${index}\\b`).test(key)) continue;
		offenders.push(`${where}  (${key.trim()})`);
	}
}

if (offenders.length > 0) {
	console.error(
		`\n${offenders.length} keyed each(es) key on a value that falls back to a constant.\n\n` +
			`  Every entry missing that field gets the SAME key, which is a duplicate key and a\n` +
			`  thrown error rather than a row drawn wrongly. Add the loop position:\n\n` +
			`      {#each people as person, at (\`\${at}:\${person.person_id ?? 'nameless'}\`)}\n`
	);
	for (const line of offenders) console.error(`    ${line}`);
	process.exit(1);
}

console.log(`Keyed eaches: ${keyed} read, none keyed on a fallback constant.`);
