import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

const DECLARES = /--hover-surface(?:-raised)?\s*:/;

function filesUnder(from: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(from)) {
		const path = join(from, entry);
		if (statSync(path).isDirectory()) {
			if (entry !== 'node_modules') found.push(...filesUnder(path));
		} else if (entry.endsWith('.svelte') || entry.endsWith('.css')) {
			found.push(path);
		}
	}
	return found;
}

function withoutComments(text: string): string {
	return text.replace(/\/\*[\s\S]*?\*\//g, '');
}

describe('the surface-step hovers', () => {
	const files = filesUnder(SOURCE);

	it('are looked for in a real tree, the stylesheet included', () => {
		expect(files.length).toBeGreaterThan(100);
		expect(files.some((path) => path.endsWith('app.css'))).toBe(true);
	});

	it('are recognized where they are declared', () => {
		expect(DECLARES.test('--hover-surface: var(--sift-scrim-strong);')).toBe(true);
		expect(DECLARES.test('--hover-surface-raised : var(--sift-surface-4);')).toBe(true);
		expect(DECLARES.test('--hover-ink: var(--sift-ink);')).toBe(false);
	});

	it('are declared nowhere', () => {
		const declaring = files
			.filter((path) => DECLARES.test(withoutComments(readFileSync(path, 'utf8'))))
			.map((path) => relative(SOURCE, path).replaceAll('\\', '/'));
		expect(declaring).toEqual([]);
	});
});
