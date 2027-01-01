import { readdir, stat } from 'node:fs/promises';
import { join } from 'node:path';

/** @param {string} frontend
 * @returns {string}
 */
export function markerPath(frontend) {
	return join(frontend, '.svelte-kit', 'build-marker');
}

/** @param {string} frontend
 * @returns {string}
 */
export function beganPath(frontend) {
	return join(frontend, '.svelte-kit', 'build-began');
}

/** @param {string} path
 * @returns {Promise<{ newest: number, oldest: number, count: number }>}
 */
export async function times(path) {
	let newest = 0;
	let oldest = Infinity;
	let count = 0;

	/** @param {string} at */
	async function visit(at) {
		let entry;
		try {
			entry = await stat(at);
		} catch {
			return;
		}
		if (entry.isDirectory()) {
			for (const child of await readdir(at)) await visit(join(at, child));
			return;
		}
		count += 1;
		newest = Math.max(newest, entry.mtimeMs);
		oldest = Math.min(oldest, entry.mtimeMs);
	}

	await visit(path);
	return { newest, oldest, count };
}

/** @param {string} marker
 * @returns {Promise<number | null>}
 */
async function markedAt(marker) {
	try {
		return (await stat(marker)).mtimeMs;
	} catch {
		return null;
	}
}

/** @param {object} asked
 * @param {string} asked.output where the built client is
 * @param {string} asked.began the file the build writes before it reads anything
 * @param {string} asked.marker the file the build writes when it finishes
 * @param {readonly string[]} asked.inputs everything the build reads
 * @param {(path: string) => string} [asked.name]
 * @returns {Promise<string | null>}
 */
export async function reasonToBuild({
	output,
	began,
	marker,
	inputs,
	name = (/** @type {string} */ path) => path
}) {
	const built = await times(output);
	if (built.count === 0) return 'there is no built client';

	const finished = await markedAt(marker);
	const started = await markedAt(began);
	if (finished === null || started === null) return 'no build has finished here';

	if (built.newest > finished) return 'the built client has changed since the last finished build';

	let newestInput = 0;
	let which = '';
	for (const input of inputs) {
		const seen = await times(input);
		if (seen.newest > newestInput) {
			newestInput = seen.newest;
			which = input;
		}
	}
	if (newestInput === 0) return 'nothing readable to build from';

	if (newestInput > started) return `${name(which)} is newer than the build`;
	return null;
}
