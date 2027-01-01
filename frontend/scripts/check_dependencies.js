import { readFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const PACKAGE = join(HERE, '..', 'package.json');
const ALLOWED = join(HERE, 'dependencies.json');

const declared = Object.keys(JSON.parse(await readFile(PACKAGE, 'utf8')).dependencies ?? {});
const allowed = JSON.parse(await readFile(ALLOWED, 'utf8'));

const complaints = [];

for (const name of declared) {
	const reason = allowed[name];
	if (typeof reason !== 'string' || reason.trim().length < 20) {
		complaints.push(
			`${name} is a runtime dependency and scripts/dependencies.json does not say why.\n` +
				`    Add it with one sentence: what it does that nothing already here does. A second\n` +
				`    component library, a floating-position helper or a toast kit is not a reason.`
		);
	}
}

for (const name of Object.keys(allowed)) {
	if (name.startsWith('_')) continue;
	if (!declared.includes(name)) {
		complaints.push(
			`${name} is in scripts/dependencies.json and package.json no longer names it. Take it out.`
		);
	}
}

if (declared.length < 5) {
	console.error(
		`\ndependencies: package.json names only ${declared.length} runtime dependencies. That is too few to be right.\n`
	);
	process.exit(1);
}

if (complaints.length > 0) {
	console.error('\nEvery runtime dependency says why it is here.\n');
	for (const complaint of complaints) console.error(`  ${complaint}\n`);
	process.exit(1);
}

console.log(`dependencies: ${declared.length} runtime dependencies, every one with a reason`);
