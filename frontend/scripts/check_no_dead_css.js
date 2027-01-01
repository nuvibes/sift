#!/usr/bin/env node
import { fileURLToPath } from 'node:url';

import { spawnTool } from './spawn-tool.js';

const CODE = 'css_unused_selector';

const checked = spawnTool(
	'npx',
	['svelte-check', '--output', 'machine', '--threshold', 'warning'],
	{ cwd: fileURLToPath(new URL('..', import.meta.url)) }
);

const output = `${checked.stdout ?? ''}${checked.stderr ?? ''}`;
if (!output.trim()) {
	console.error('check_no_dead_css: the checker produced no output, so it proved nothing.');
	process.exit(2);
}

const dead = output
	.split('\n')
	.filter((line) => line.includes(CODE))
	.map((line) => line.trim());

if (dead.length > 0) {
	console.error(`These style rules match nothing, so whatever they were dressing is undressed:\n`);
	for (const line of dead) console.error(`  ${line}`);
	console.error(
		`\nA selector that reaches no element leaves its control wearing the browser default.` +
			`\nFix the selector, or delete the rule if the thing it dressed is gone.\n`
	);
	process.exit(1);
}

console.log('No dead style rules.');
