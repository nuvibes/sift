import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

const SET_ELSEWHERE = new Set([
	'--bits-select-anchor-width',
	'--bits-select-content-available-height',
	'--bits-combobox-anchor-width',
	'--hue',
	'--level',
	'--mini-x',
	'--mini-y',
	'--mini-w',
	'--mini-h',
	'--at',
	'--tabs',
	'--verbs'
]);

const EXTENSIONS = ['.svelte', '.css', '.ts'];

function sources(directory: string, found: string[] = []): string[] {
	for (const entry of readdirSync(directory)) {
		if (entry === 'node_modules' || entry === '.svelte-kit') continue;
		const path = join(directory, entry);
		if (statSync(path).isDirectory()) sources(path, found);
		else if (EXTENSIONS.some((extension) => entry.endsWith(extension))) found.push(path);
	}
	return found;
}

function withoutComments(text: string): string {
	return text.replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:])\/\/.*$/gm, '$1');
}

function survey(): { used: Map<string, string>; defined: Set<string> } {
	const used = new Map<string, string>();
	const defined = new Set<string>();
	for (const path of sources(SOURCE)) {
		const text = withoutComments(readFileSync(path, 'utf8'));
		for (const match of text.matchAll(/var\(\s*(--[\w-]+)\s*\)/g)) {
			if (!used.has(match[1])) used.set(match[1], path);
		}
		for (const match of text.matchAll(/(--[\w-]+)\s*:/g)) defined.add(match[1]);
		for (const match of text.matchAll(/style:(--[\w-]+)\s*=/g)) defined.add(match[1]);
	}
	return { used, defined };
}

describe('the design tokens the interface reads', () => {
	it('are all defined somewhere', () => {
		const { used, defined } = survey();
		const missing = [...used]
			.filter(([name]) => !defined.has(name) && !SET_ELSEWHERE.has(name))
			.map(([name, path]) => `${name} (first read in ${path.slice(SOURCE.length)})`);

		expect(missing, 'read but never defined: the declaration is silently dropped').toEqual([]);
	});

	it('is the only place a primitive is read', () => {
		const offenders: string[] = [];
		for (const path of sources(SOURCE)) {
			if (path.endsWith('app.css')) continue;
			const text = withoutComments(readFileSync(path, 'utf8'));
			for (const match of text.matchAll(/var\(\s*(--p-[\w-]+)/g)) {
				offenders.push(`${match[1]} in ${path.slice(SOURCE.length)}`);
			}
		}
		expect(offenders, 'a component reached past the semantic layer to a primitive').toEqual([]);
	});

	it('would notice a component reading one', () => {
		const tokens = readFileSync(join(SOURCE, 'app.css'), 'utf8');
		expect([...withoutComments(tokens).matchAll(/var\(\s*(--p-[\w-]+)/g)].length).toBeGreaterThan(
			0
		);
	});

	it('finds a property that is read and never defined', () => {
		const { defined } = survey();
		expect(defined.has('--a-token-nobody-declared')).toBe(false);
		expect(SET_ELSEWHERE.has('--a-token-nobody-declared')).toBe(false);
	});
});
