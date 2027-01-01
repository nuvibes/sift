import { spawn } from 'node:child_process';
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

import { clearEarlier } from './earlier.mjs';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const ROOT = resolve(HERE, '../..');

const CANDIDATES =
	process.platform === 'win32'
		? [join('.venv', 'Scripts', 'python.exe'), join('.venv', 'bin', 'python')]
		: [join('.venv', 'bin', 'python'), join('.venv', 'Scripts', 'python.exe')];

const python = CANDIDATES.map((rel) => join(ROOT, rel)).find(existsSync);
if (python === undefined) {
	console.error('e2e/serve.mjs: no interpreter in .venv.');
	console.error(`  Looked for: ${CANDIDATES.join(', ')}`);
	console.error('  Create it first (uv sync) so the tests run the version everything else does.');
	process.exit(1);
}

const slot = Number(process.argv[2] ?? 0);
if (!Number.isInteger(slot) || slot < 0) {
	console.error(
		`e2e/serve.mjs: the worker's slot is a whole number from 0, not ${process.argv[2]}.`
	);
	process.exit(1);
}

const bases = [process.env.SIFT_DATA_DIR, process.env.SIFT_CACHE_DIR].map(
	(named) => named || tmpdir()
);
for (const base of bases) {
	mkdirSync(base, { recursive: true });
	clearEarlier(base, slot);
}
const made = bases.map((base) => mkdtempSync(join(base, `sift-e2e-${slot}-`)));

const browseRoot = process.env.E2E_MEDIA;
if (!browseRoot) {
	console.error('e2e/serve.mjs: E2E_MEDIA names no media area. Playwright sets it.');
	process.exit(1);
}
rmSync(browseRoot, { recursive: true, force: true });
mkdirSync(browseRoot, { recursive: true });

const settings = {
	SIFT_DATA_DIR: made[0],
	SIFT_CACHE_DIR: made[1],
	SIFT_PORT: String(5399 + 2 * slot),
	SIFT_LOG_LEVEL: 'INFO',
	PYTHONPATH: [join(ROOT, 'src'), process.env.PYTHONPATH].filter(Boolean).join(delimiter)
};

const child = spawn(python, ['-m', 'sift.main'], {
	cwd: ROOT,
	stdio: ['inherit', 'pipe', 'inherit'],
	env: { ...process.env, ...settings }
});

const RESULTS = resolve(HERE, '../test-results');
mkdirSync(RESULTS, { recursive: true });
const kept = createWriteStream(join(RESULTS, `server-${slot}.log`));

function worthSaying(line) {
	try {
		return !['info', 'debug'].includes(JSON.parse(line).level);
	} catch {
		return true;
	}
}

createInterface({ input: child.stdout }).on('line', (line) => {
	kept.write(`${line}\n`);
	if (worthSaying(line)) console.log(line);
});

// quirk: Node's force option does not swallow the EPERM Windows gives for a folder with a file open in it
function tidy() {
	for (const folder of made) {
		try {
			rmSync(folder, { recursive: true, force: true });
		} catch (reason) {
			console.error(`e2e/serve.mjs: could not remove ${folder}: ${reason}`);
		}
	}
}

child.on('exit', (code, signal) => {
	console.error(`e2e/serve.mjs: the server exited (code ${code}, signal ${signal}).`);
	tidy();
	process.exit(signal !== null ? 1 : (code ?? 0));
});

for (const signal of ['SIGINT', 'SIGTERM']) {
	process.on(signal, () => {
		child.kill();
		tidy();
	});
}
