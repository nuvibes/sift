// What a source file imports from this tree, and everything it reaches that way.

import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { SOURCE } from './tree.js';

/** @type {Map<string, string[]>} */
const importCache = new Map();

/** The files a module imports from `$lib` or by a relative path. @type {(from: string, text: string) => string[]} */
export function importsOf(from, text) {
	const key = `${from}\n${text.length}`;
	const known = importCache.get(key);
	if (known) return known;
	/** @type {string[]} */
	const found = [];
	for (const match of text.matchAll(/(?:from|import)\s*\(?\s*'([^']+)'/g)) {
		const spec = match[1];
		let base;
		if (spec.startsWith('$lib/')) base = 'lib/' + spec.slice(5);
		else if (spec.startsWith('.')) base = join(dirname(from), spec).split('\\').join('/');
		else continue;
		for (const tail of ['', '.ts', '.svelte.ts', '.js', '/index.ts']) {
			if (/\.(svelte|ts|js)$/.test(base + tail) && existsSync(join(SOURCE, base + tail))) {
				found.push(base + tail);
				break;
			}
		}
	}
	importCache.set(key, found);
	return found;
}

/** `file` and all it reaches, at most `most` imports away. @type {(file: string, read: (path: string) => string, most?: number) => Set<string>} */
export function reached(file, read, most = Infinity) {
	const seen = new Set([file]);
	let wave = [file];
	for (let depth = 0; depth < most && wave.length > 0; depth += 1) {
		const next = [];
		for (const path of wave) {
			for (const one of importsOf(path, read(path))) {
				if (seen.has(one) || /\.(test|spec)\./.test(one)) continue;
				seen.add(one);
				next.push(one);
			}
		}
		wave = next;
	}
	return seen;
}
