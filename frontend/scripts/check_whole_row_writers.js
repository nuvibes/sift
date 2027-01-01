import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everyFile, fromSource, FRONTEND, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const PUT = /\bapi\s*\.put(?:<[^()]*>)?\(\s*(`(?:\$\{[^}]*\}|[^`])*`|'[^']*')/g;
const PARTIAL = 'Only the fields the caller actually sent are written.';

/** @param {string} address */
const shape = (address) => address.replace(/\$\{[^}]*\}|\{[^}]*\}/g, '*');

/** @type {{ paths: Record<string, { put?: { description?: string } }> }} */
const described = JSON.parse(await readFile(join(FRONTEND, 'openapi.json'), 'utf8'));
const partial = new Set(
	Object.entries(described.paths)
		.filter(([, one]) => one.put?.description?.includes(PARTIAL))
		.map(([path]) => shape(path).replace(/^\/api/, ''))
);

/** @type {Map<string, Set<string>>} */
const writers = new Map();
for (const path of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	if (/\.(test|spec)\.ts$/.test(path)) continue;
	const text = withoutComments(await readFile(path, 'utf8'));
	for (const [, address] of text.matchAll(PUT)) {
		const where = shape(address.slice(1, -1));
		writers.set(where, (writers.get(where) ?? new Set()).add(fromSource(path)));
	}
}

const shared = [...writers]
	.filter(([address, files]) => files.size > 1 && !partial.has(address))
	.map(([address, files]) => `${address}  ${[...files].sort().join(', ')}`)
	.sort();

const complaint = await ratchet('whole-row-writers', 'sharedAddresses', shared.length, {
	what: 'addresses that two files each write whole',
	instead:
		'One of them can write over what the other changed. Give the address one writer, or let its\n' +
		`    route take the fields that changed and say so in its description: "${PARTIAL}"`,
	offenders: shared
});

if (complaint) {
	console.error(complaint);
	process.exit(1);
}

console.log(`whole-row-writers: ${shared.length} (at the recorded number)`);
