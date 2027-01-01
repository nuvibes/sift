import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { spawnTool } from './spawn-tool.js';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');

const ALLOWED = new Set([
	'MIT',
	'ISC',
	'BSD-2-Clause',
	'BSD-3-Clause',
	'0BSD',
	'Apache-2.0',
	'Zlib',
	'Python-2.0',
	'BlueOak-1.0.0',
	'CC0-1.0',
	'CC-BY-4.0',
	'Unlicense',
	'WTFPL',
	'OFL-1.1',
	'MIT-0',
	'MPL-2.0',
	'AGPL-3.0-or-later',
	'AGPL-3.0-only',
	'GPL-3.0-or-later',
	'GPL-2.0-or-later',
	'LGPL-3.0-or-later',
	'LGPL-2.1-or-later'
]);

const READ_FROM_ITS_OWN_LICENSE_FILE = new Map([['svelte-toolbelt@0.10.7', 'MIT']]);

function isAllowed(expression) {
	if (!expression) return false;
	const clean = expression.replace(/[()]/g, ' ').trim();
	if (ALLOWED.has(clean)) return true;

	if (/\bOR\b/i.test(clean)) {
		return clean.split(/\bOR\b/i).some((part) => isAllowed(part.trim()));
	}
	if (/\bAND\b/i.test(clean)) {
		return clean.split(/\bAND\b/i).every((part) => isAllowed(part.trim()));
	}
	return false;
}

const listed = spawnTool('npm', ['ls', '--all', '--json', '--long'], {
	cwd: root,
	encoding: 'utf8',
	maxBuffer: 64 * 1024 * 1024
});

const seen = new Map();

function visit(node) {
	for (const [name, dep] of Object.entries(node.dependencies ?? {})) {
		if (!dep.version) continue;

		const key = `${name}@${dep.version}`;
		if (!seen.has(key)) {
			seen.set(key, dep.license ?? dep.licenses ?? null);
			visit(dep);
		}
	}
}

if (!listed.stdout || listed.stdout.trim() === '') {
	console.error(
		`could not list the installed packages: ${listed.error ?? listed.stderr ?? 'no output'}`
	);
	process.exit(1);
}

visit(JSON.parse(listed.stdout));

if (seen.size === 0) {
	console.error('no packages found to check. Run npm install first.');
	process.exit(1);
}

const refused = [];
for (const [pkg, license] of seen) {
	const declared = typeof license === 'object' && license !== null ? license.type : license;
	const expression = declared ?? READ_FROM_ITS_OWN_LICENSE_FILE.get(pkg) ?? null;
	if (!isAllowed(expression)) refused.push(`${pkg}  ${expression ?? '(no licence declared)'}`);
}

if (refused.length > 0) {
	console.error('These packages are not known to be compatible with the licence Sift ships:\n');
	for (const line of refused) console.error(`  ${line}`);
	console.error(
		'\nCheck the licence, and if it can be combined with the AGPL add it to the list in this ' +
			'file. A package with no declared licence has to be read before it can be trusted: the ' +
			'default is no permission at all, not permission by omission.'
	);
	process.exit(1);
}

console.log(`ok   ${seen.size} packages, every licence compatible`);
