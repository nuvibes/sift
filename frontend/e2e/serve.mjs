/*
 * The application, for the end-to-end tests to run against.
 *
 * The real server, serving the real built client, on the real port, because that is the only
 * arrangement where the policy, the fallback route and the fonts are the ones an install has. A dev
 * server would answer every one of these tests correctly while the shipped app served a blank page.
 *
 * The data directory is a fresh temporary one each run: the tests sign accounts in and out, and a
 * run must not touch a real library or leave anything behind.
 *
 * ## Why Node and not a shell script
 *
 * Two faults on Windows, either of which alone is fatal and neither of which looks like what it is:
 *
 * ONE: a virtual environment puts its interpreter in `bin/` on POSIX and in `Scripts/` with an
 * `.exe` on Windows; a script naming the POSIX path makes Playwright report "Process from
 * config.webServer was not able to start. Exit code: 127", which says nothing about a missing
 * interpreter.
 *
 * TWO, and worse: `bash` on the Windows PATH can resolve to WSL's bash, not to Git for Windows'.
 * WSL hands a Windows process only the variables `WSLENV` names, and it names none by default, so
 * every setting a shell script exported would be silently dropped, and the backend would come up on
 * its DEFAULT port and DEFAULT data directory: against a real library, looking like a passing run.
 *
 * Node removes both: there is no shell to resolve, and `spawn` is handed an explicit environment
 * that reaches the child on every platform. The same reasoning as `frontend/scripts/spawn-tool.js`.
 */

import { spawn } from 'node:child_process';
import { createWriteStream, existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

import { clearEarlier } from './earlier.mjs';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const ROOT = resolve(HERE, '../..');

/* Both layouts, the running platform's first, exactly as scripts/venv_tool.py does for the hooks. */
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

/* Which worker this server is for: its port, its library and its media area are its own, so
 * two workers never write one library. `e2e/own.ts` gives a worker the same answers. */
const slot = Number(process.argv[2] ?? 0);
if (!Number.isInteger(slot) || slot < 0) {
	console.error(
		`e2e/serve.mjs: the worker's slot is a whole number from 0, not ${process.argv[2]}.`
	);
	process.exit(1);
}

/* A new folder each run for the data and for the cache: inside the folder the run names for
 * each when it names one, inside the system's temporary folder otherwise. Never the folder
 * Sift uses when none is given, and never inside this checkout. */
const bases = [process.env.SIFT_DATA_DIR, process.env.SIFT_CACHE_DIR].map(
	(named) => named || tmpdir()
);
for (const base of bases) {
	mkdirSync(base, { recursive: true });
	// Before either is made: where neither is named the two share one base.
	clearEarlier(base, slot);
}
const made = bases.map((base) => mkdtempSync(join(base, `sift-e2e-${slot}-`)));

/* Where the tests put the folders they add to the library: `MEDIA` in own.ts, handed over by
 * `playwright.config.ts` so the two cannot name it differently. Emptied each run so a previous
 * run's folders are not still there. It is not a setting of the server's: the picker browses
 * wherever the library's roots are. */
const browseRoot = process.env.E2E_MEDIA;
if (!browseRoot) {
	console.error('e2e/serve.mjs: E2E_MEDIA names no media area. Playwright sets it.');
	process.exit(1);
}
rmSync(browseRoot, { recursive: true, force: true });
mkdirSync(browseRoot, { recursive: true });

/* NOT 5171. That is the port a real install runs on, and a machine running this suite may be
 * running one, so binding it either collides with somebody's library or, worse, hands the whole
 * run to it. The tests never touch a port a person would have open. */
/* Every line Sift logs, a line a request among them, is kept in `test-results/server-<slot>.log`:
 * a page that never got one of its files is read there, after the run. The run's own output gets
 * warnings and worse, and whatever is not a log line; tens of thousands of requests would bury them.
 */
const settings = {
	SIFT_DATA_DIR: made[0],
	SIFT_CACHE_DIR: made[1],
	// Two ports a worker, as `portOf` in own.ts: the server takes the one after its own too.
	SIFT_PORT: String(5399 + 2 * slot),
	SIFT_LOG_LEVEL: 'INFO',
	/* This tree's server and client, even where its .venv is a link to another tree's. */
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

/** Whether a line belongs in the run's output: anything but an ordinary line of the log. */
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

/*
 * Throwing away the run's data directory, and NEVER throwing while doing it.
 *
 * `force: true` swallows "it was not there"; it does not swallow EPERM, and on Windows EPERM is
 * what a directory answers while anything still holds a handle inside it. The venv's `python.exe`
 * is a trampoline that runs the real interpreter as a CHILD, so the moment this process sees an
 * exit the database files can still be open in a process that is on its way out: a race this
 * cannot win and does not need to: the next run makes its own, and takes this one away.
 *
 * A throw here would print a `node:fs` stack over the one fact worth having (what the server
 * exited WITH), and every remaining spec would fail instantly against a port with nothing on it.
 */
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
	/*
	 * SAID OUT LOUD, because Playwright stops the whole run the moment this process ends and the
	 * report it writes says only that the web server exited. An orderly stop and a kill look the
	 * same from the browser's side (a port that answers nothing), and they want opposite
	 * repairs, so the code and the signal are printed where the run's output will carry them.
	 */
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
