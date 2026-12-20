// The built client is one build: every file the page loads is there, and nothing else is.
//
// Two builds writing into `src/sift/web` at once leave a page shell from one and chunks from the
// other. The server serves it, and the browser draws a black page. This reads the output after the
// build and refuses: a SvelteKit global named twice, a shell whose version is not `version.json`'s,
// a file the shell or a chunk imports that is missing, or a file under `_app/immutable` that
// nothing reaches. The last step of `npm run build`, before the build is marked finished.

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
