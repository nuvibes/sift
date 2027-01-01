import { mkdir, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { markerPath } from './lib/build-freshness.js';

const marker = markerPath(join(dirname(fileURLToPath(import.meta.url)), '..'));
await mkdir(dirname(marker), { recursive: true });
await writeFile(marker, 'Written when a build of the client finished. Its time is the answer.\n');
