import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';

const CSS = readFileSync(
	resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css'),
	'utf8'
);

function declared(name: string): string | null {
	const match = CSS.match(new RegExp(`^\\s*${name}:\\s*([^;]+);`, 'm'));
	return match ? match[1].trim() : null;
}

describe('the hold threshold', () => {
	it('is the same number in the stylesheet as in the gesture', () => {
		const css = declared('--press-hold');
		expect(css, '--press-hold is not declared in app.css').not.toBeNull();
		expect(
			css,
			`app.css says --press-hold: ${css}, tile-gesture says ${PRESS_HOLD_MS}ms. ` +
				'The cue and the count have to finish together.'
		).toBe(`${PRESS_HOLD_MS}ms`);
	});
});

describe('a row that collapses to nothing', () => {
	const COMPONENTS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

	function everySvelteFile(dir: string): string[] {
		const found: string[] = [];
		for (const entry of readdirSync(dir, { withFileTypes: true })) {
			if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
			const full = join(dir, entry.name);
			if (entry.isDirectory()) found.push(...everySvelteFile(full));
			else if (entry.name.endsWith('.svelte')) found.push(full);
		}
		return found;
	}

	const COLLAPSING = /grid-template-rows:\s*0fr\s*;/;

	function blocks(source: string): string[] {
		return [...source.matchAll(/\{([^{}]*)\}/g)].map((match) => match[1]);
	}

	function clipsAndMayShrink(source: string): boolean {
		return blocks(source).some(
			(block) =>
				/overflow(-block)?:\s*hidden\s*;/.test(block) && /min-block-size:\s*0(px)?\s*;/.test(block)
		);
	}

	it('says how, in the rule that does the clipping', () => {
		const guilty: string[] = [];
		for (const path of everySvelteFile(COMPONENTS)) {
			const source = readFileSync(path, 'utf8');
			if (!COLLAPSING.test(source)) continue;
			if (clipsAndMayShrink(source)) continue;
			guilty.push(relative(COMPONENTS, path));
		}
		expect(
			guilty,
			'These declare `grid-template-rows: 0fr` and no rule in them both clips and may shrink.\n' +
				'A bare fr track is `minmax(auto, fr)`, so it is floored at its content and the band\n' +
				'never closes. The clipped child needs `overflow: hidden` AND `min-block-size: 0` in\n' +
				'the same rule, or the track needs `minmax(0, 0fr)`.\n  ' +
				guilty.join('\n  ')
		).toEqual([]);
	});

	it('is reading a real list, not an empty room', () => {
		const collapsing = everySvelteFile(COMPONENTS).filter((path) =>
			COLLAPSING.test(readFileSync(path, 'utf8'))
		);
		expect(
			collapsing.length,
			'nothing declares a collapsing row. Has the pattern moved?'
		).toBeGreaterThan(1);
	});
});

describe('the interaction layer', () => {
	const REQUIRED = [
		'--layer-hover',
		'--hover-ink',
		'--press-scale',
		'--lift-y',
		'--lift-y-sm',
		'--lift-scale',
		'--disabled-opacity',
		'--control-height',
		'--control-height-sm',
		'--chip-height-sm',
		'--chip-height',
		'--chip-height-lg',
		'--chip-pad',
		'--chip-pad-lg',
		'--chip-gap',
		'--chip-icon',
		'--page-pad',
		'--page-gap',
		'--page-footer-height'
	];

	for (const token of REQUIRED) {
		it(`declares ${token}`, () => {
			expect(
				declared(token),
				`${token} is used by the contract and missing from app.css`
			).not.toBeNull();
		});
	}

	it('expresses every colour it carries in terms of a semantic, never a primitive', () => {
		for (const token of ['--hover-ink']) {
			const value = declared(token);
			expect(value, `${token} is missing`).not.toBeNull();
			expect(value, `${token} reads a primitive; it must read a --sift-* semantic`).not.toMatch(
				/var\(--p-/
			);
			expect(value, `${token} should be defined as a --sift-* token`).toMatch(/var\(--sift-/);
		}
	});
});

describe('the fill red', () => {
	const COMPONENTS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');

	function everySvelteFile(dir: string): string[] {
		const found: string[] = [];
		for (const entry of readdirSync(dir, { withFileTypes: true })) {
			if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
			const full = join(dir, entry.name);
			if (entry.isDirectory()) found.push(...everySvelteFile(full));
			else if (entry.name.endsWith('.svelte')) found.push(full);
		}
		return found;
	}

	it('is never a text colour', () => {
		const guilty: string[] = [];
		for (const path of everySvelteFile(COMPONENTS)) {
			const source = readFileSync(path, 'utf8');
			for (const line of source.split('\n')) {
				if (/(^|[^-\w])color:\s*var\(--sift-bad\)/.test(line)) {
					guilty.push(`${relative(COMPONENTS, path)}: ${line.trim()}`);
				}
			}
		}
		expect(
			guilty,
			'--sift-bad is the FILL, and it does not clear the contrast floor for words on its own\n' +
				'tint. Use --sift-bad-text for anything a person reads.\n  ' +
				guilty.join('\n  ')
		).toEqual([]);
	});
});
