/*
 * Format the shell files a commit is touching, from the shell's own directory, where prettier
 * and its configuration live. Prettier's own entry point is run by node: on Windows `npx` is a
 * `.cmd`, which node will not start without a shell, and a shell would split a name with a space.
 */
import { spawnSync } from 'node:child_process';
import { dirname, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const desktop = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const prettier = resolve(desktop, 'node_modules', 'prettier', 'bin', 'prettier.cjs');

const files = process.argv
	.slice(2)
	.map((given) => relative(desktop, resolve(process.cwd(), given)));
if (files.length === 0) process.exit(0);

const done = spawnSync(process.execPath, [prettier, '--write', '--ignore-unknown', ...files], {
	cwd: desktop,
	stdio: 'inherit'
});
process.exit(done.status ?? 1);
