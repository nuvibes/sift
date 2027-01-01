import { mkdir, rm, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { beganPath, markerPath } from './lib/build-freshness.js';

const frontend = join(dirname(fileURLToPath(import.meta.url)), '..');
const finished = markerPath(frontend);
await mkdir(dirname(finished), { recursive: true });

if (process.argv[2] === 'began') {
	await rm(finished, { force: true });
	await writeFile(
		beganPath(frontend),
		'Written when a build of the client began to read its files. Its time is the answer.\n'
	);
} else {
	await writeFile(
		finished,
		'Written when a build of the client finished. Its time is the answer.\n'
	);
}
