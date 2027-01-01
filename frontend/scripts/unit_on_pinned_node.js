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
		console.error(refusal);
		process.exit(1);
	}
}
