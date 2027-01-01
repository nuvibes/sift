import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, posix, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

import { oneBuild } from './lib/one-build.js';

const OUTPUT =
	process.argv[2] ??
	join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'src', 'sift', 'web');

/** @param {string} dir @returns {AsyncGenerator<string>} */
async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) yield* walk(path);
		else yield path;
	}
}

/** @type {Map<string, string>} */
const files = new Map();
try {
	for await (const path of walk(OUTPUT)) {
		const name = relative(OUTPUT, path).split(sep).join(posix.sep);
		files.set(name, /\.(html|js|css|json)$/.test(name) ? await readFile(path, 'utf8') : '');
	}
} catch (error) {
	console.error(`cannot read the built client in ${OUTPUT}: ${error}`);
	process.exit(1);
}

const faults = oneBuild(files);
if (faults.length > 0) {
	console.error('The built client is not one build:\n');
	for (const fault of faults) console.error(`  ${fault}`);
	console.error('\nTwo builds wrote into one folder. Build again with nothing else building.');
	process.exit(1);
}
console.log(`ok   ${files.size} built files, one build`);
