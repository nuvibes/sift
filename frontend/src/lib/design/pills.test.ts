import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const COMMON = join(SOURCE, 'lib', 'components', 'common');

const PILLS = ['Chip.svelte', 'Badge.svelte'];

const REQUIRED = ['display: inline-flex;', 'align-items: center;', 'line-height: 1;'];

function sourceOf(file: string): string {
	return readFileSync(join(COMMON, file), 'utf8');
}

function pillRule(source: string, className: string): string {
	const start = source.indexOf(`\n\t.${className} {`);
	expect(start, `no .${className} rule to read`).toBeGreaterThan(-1);
	const end = source.indexOf('\n\t}', start);
	return source.slice(start, end);
}

describe('every pill centres its contents the same way', () => {
	for (const file of PILLS) {
		const className = file.replace('.svelte', '').toLowerCase();

		it(`${file} declares the whole centring set`, () => {
			const rule = pillRule(sourceOf(file), className);
			for (const declaration of REQUIRED) {
				expect(rule, `${file} is missing "${declaration}"`).toContain(declaration);
			}
		});

		it(`${file} sizes itself with a logical property`, () => {
			const rule = pillRule(sourceOf(file), className);
			expect(rule, `${file} uses the physical "height"`).not.toMatch(/\n\t\theight:/);
		});
	}

	it('is reading real files, not an empty list', () => {
		expect(PILLS.length).toBeGreaterThan(1);
		for (const file of PILLS) expect(sourceOf(file).length).toBeGreaterThan(500);
	});
});
