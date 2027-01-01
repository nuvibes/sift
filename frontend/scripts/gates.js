import { spawn } from 'node:child_process';
import { readdir } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { RATCHET_FELL } from './lib/tree.js';

const HERE = dirname(fileURLToPath(import.meta.url));

const NOT_HERE = {
	'check_no_dead_css.js': 'runs svelte-check, a full type pass',
	'check_client_coverage.js': 'runs the whole unit suite',
	'check_no_external_refs.js': 'reads the built output, not the source',
	'check_one_build.js': 'reads the built output; the last check of `npm run build`'
};

function run(script, args = []) {
	return new Promise((resolve) => {
		const child = spawn(process.execPath, [join(HERE, script), ...args], { cwd: join(HERE, '..') });
		let out = '';
		child.stdout.on('data', (chunk) => (out += chunk));
		child.stderr.on('data', (chunk) => (out += chunk));
		child.on('close', (code) => resolve({ script, code: code ?? 1, out }));
	});
}

const gates = (await readdir(HERE))
	.filter((name) => /^check_.*\.js$/.test(name) && !(name in NOT_HERE))
	.sort();

if (gates.length < 20) {
	console.error(
		`gates: found only ${gates.length} check scripts beside this file. That is too few to be right.`
	);
	process.exit(1);
}

const started = Date.now();
const results = await Promise.all(gates.map((gate) => run(gate)));

const fell = results.filter((one) => one.code !== 0 && one.out.includes(RATCHET_FELL));
const failed = results.filter((one) => one.code !== 0 && !one.out.includes(RATCHET_FELL));

const recorded = [];
for (const one of fell) {
	const again = await run(one.script, ['--record']);
	if (again.code === 0) recorded.push(one.script);
	else failed.push(again);
}

const seconds = ((Date.now() - started) / 1000).toFixed(1);

for (const one of failed) {
	console.error(`\n--- ${one.script} ---\n${one.out.trim()}\n`);
}
if (recorded.length > 0) {
	console.error(
		`\nRecorded ${recorded.length} ratchet(s) that fell: ${recorded.join(', ')}.\n` +
			`scripts/gate-baselines.json changed. Stage it and commit again: the number can only go down, and now it has.\n`
	);
}

if (failed.length > 0 || recorded.length > 0) {
	console.error(
		`gates: ${failed.length} failed, ${recorded.length} recorded, of ${gates.length} in ${seconds}s`
	);
	process.exit(1);
}

console.log(`gates: ${gates.length} structural gates green in ${seconds}s`);
