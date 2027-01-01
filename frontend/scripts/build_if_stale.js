import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { beganPath, markerPath, reasonToBuild } from './lib/build-freshness.js';
import { spawnTool } from './spawn-tool.js';

const here = dirname(fileURLToPath(import.meta.url));
const frontend = join(here, '..');
const repo = join(frontend, '..');

const OUTPUT = join(repo, 'src', 'sift', 'web');

const INPUTS = [
	join(frontend, 'src'),
	join(frontend, 'static'),
	join(frontend, 'scripts'),
	join(frontend, 'package.json'),
	join(frontend, 'package-lock.json'),
	join(frontend, 'vite.config.ts'),
	join(frontend, 'tsconfig.json'),
	join(frontend, '.npmrc'),
	join(repo, 'docs-site', 'src'),
	join(repo, 'docs-site', 'generated'),
	join(repo, 'docs-site', 'astro.config.mjs')
];

async function whyBuild() {
	if (process.env.FORCE_WEB_BUILD === '1') return 'FORCE_WEB_BUILD=1';
	return await reasonToBuild({
		output: OUTPUT,
		began: beganPath(frontend),
		marker: markerPath(frontend),
		inputs: INPUTS,
		name: (path) => path.replace(repo + '/', '')
	});
}

const reason = await whyBuild();
if (reason === null) {
	console.log('ok   the built client is current (FORCE_WEB_BUILD=1 to build anyway)');
	process.exit(0);
}

console.log(`building the client: ${reason}`);
const built = spawnTool('npm', ['run', 'build'], { cwd: frontend, stdio: 'inherit' });
process.exit(built.status ?? 1);
