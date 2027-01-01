import { spawnSync } from 'node:child_process';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const prettier = resolve(frontend, 'node_modules', 'prettier', 'bin', 'prettier.cjs');

const files = process.argv
	.slice(2)
	.map((given) => relative(frontend, resolve(process.cwd(), given)));

if (files.length === 0) process.exit(0);

const done = spawnSync(process.execPath, [prettier, '--write', ...files], {
	cwd: frontend,
	stdio: 'inherit'
});
process.exit(done.status ?? 1);
