#!/usr/bin/env node
import { readdirSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

// quirk: A file URL's pathname on Windows starts with a slash before the drive, which no file call accepts
const SRC = fileURLToPath(new URL('../src', import.meta.url));

function walk(dir) {
	const out = [];
	for (const entry of readdirSync(dir)) {
		const full = join(dir, entry);
		if (statSync(full).isDirectory()) out.push(...walk(full));
		else out.push(full);
	}
	return out;
}

const files = walk(SRC);
const problems = [];

const byLowerPath = new Map();
for (const f of files) {
	const key = f.toLowerCase();
	const seen = byLowerPath.get(key);
	if (seen !== undefined) {
		problems.push(
			`two paths differ only by capitals, so only one survives a checkout on Windows or macOS:\n` +
				`      ${relative(SRC, seen)}\n      ${relative(SRC, f)}`
		);
	}
	byLowerPath.set(key, f);
}

const components = new Set();
for (const f of files) {
	if (f.endsWith('.svelte') && !f.endsWith('.svelte.ts')) components.add(f.toLowerCase());
}
for (const f of files) {
	if (!f.endsWith('.svelte.ts') || f.endsWith('.svelte.test.ts')) continue;
	const asImported = f.slice(0, -3).toLowerCase();
	if (components.has(asImported)) {
		problems.push(
			`this module is imported as "${relative(SRC, f).slice(0, -3)}", which a case-insensitive\n` +
				`      filesystem resolves to the component beside it instead:\n` +
				`      module:    ${relative(SRC, f)}\n` +
				`      shadowed by: ${relative(SRC, f.slice(0, -3))}\n` +
				`      Rename the module: the convention is a "-state" suffix.`
		);
	}
}

if (problems.length > 0) {
	console.error(`check_case_collisions: ${problems.length} problem(s)\n`);
	for (const p of problems) console.error(`  - ${p}\n`);
	process.exit(1);
}
console.log(
	`check_case_collisions: ${files.length} files, no name a case-insensitive disk confuses`
);
