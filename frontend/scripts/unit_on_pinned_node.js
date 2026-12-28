// Run by vitest before any test file (`globalSetup` in `vite.config.ts`), however the run was
// started: stops it, in plain words, on any Node.js but the pinned one. See `lib/node-version.js`.

import { readFileSync } from 'node:fs';

import { nodeVerdict } from './lib/node-version.js';

export default function onThePinnedNode() {
	const { refusal, warning } = nodeVerdict({
		running: process.version,
		pinned: readFileSync(new URL('../../.nvmrc', import.meta.url), 'utf8'),
		env: process.env
	});
	if (warning) console.warn(warning);
	if (refusal) {
		// Not thrown: a stack trace would bury the one thing to read.
		console.error(refusal);
		process.exit(1);
	}
}
