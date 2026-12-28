/*
 * What counts as a phone, asked of windows by their size and pointer, and every stylesheet held to
 * the one spelling of the question.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { DESK_WIDTH, PHONE_WIDTH, SIDEWAYS_PHONE } from './phone-width.svelte';

interface Window {
	width: number;
	height: number;
	coarse: boolean;
}

/** A media query's answer for a window: `not`, `and`, brackets and the comma, as a browser reads. */
function answers(query: string, { width, height, coarse }: Window): boolean {
	const facts = query
		.replace(/\(pointer: coarse\)/g, String(coarse))
		.replace(/\((min|max)-(width|height): (\d+)px\)/g, (_all, end, side, length) => {
			const has = side === 'width' ? width : height;
			return String(end === 'min' ? has >= Number(length) : has <= Number(length));
		});
	const settle = (words: string): string => {
		const inner = words.replace(/\(([^()]*)\)/g, (_all, held) => settle(held));
		if (inner !== words) return settle(inner);
		return String(
			words.split(',').some((one) =>
				one
					.trim()
					.split(' and ')
					.every((term) => term === 'true' || term === 'not false')
			)
		);
	};
	return settle(facts) === 'true';
}

describe('what is a phone', () => {
	it.each([
		['a phone upright', { width: 412, height: 796, coarse: true }, true],
		['a phone on its side', { width: 872, height: 336, coarse: true }, true],
		['the widest phone on its side', { width: 997, height: 448, coarse: true }, true],
		['a narrow desktop window', { width: 700, height: 900, coarse: false }, true],
		['a short desktop window', { width: 960, height: 400, coarse: false }, false],
		['a desktop window', { width: 1600, height: 1000, coarse: false }, false],
		['a tablet upright', { width: 800, height: 1180, coarse: true }, false],
		['a tablet on its side', { width: 1280, height: 700, coarse: true }, false],
		['a tablet on its side, typing', { width: 1280, height: 400, coarse: true }, false]
	])('%s', (_what, window, phone) => {
		expect(answers(PHONE_WIDTH, window)).toBe(phone);
	});

	it.each([
		['a phone on its side', { width: 872, height: 336, coarse: true }, true],
		['the smallest phone on its side', { width: 568, height: 320, coarse: true }, true],
		['a phone upright, typing', { width: 412, height: 420, coarse: true }, false],
		['a phone upright', { width: 412, height: 796, coarse: true }, false],
		['a tablet on its side, typing', { width: 1280, height: 400, coarse: true }, false],
		['a short desktop window', { width: 700, height: 400, coarse: false }, false]
	])('on its side: %s', (_what, window, sideways) => {
		expect(answers(SIDEWAYS_PHONE, window)).toBe(sideways);
		if (sideways) expect(answers(PHONE_WIDTH, window)).toBe(true);
	});

	it('is one or the other in every window, on either side of each number', () => {
		for (const width of [767, 768, 1023, 1024])
			for (const height of [500, 501])
				for (const coarse of [true, false]) {
					const window = { width, height, coarse };
					expect(answers(DESK_WIDTH, window), JSON.stringify(window)).toBe(
						!answers(PHONE_WIDTH, window)
					);
				}
	});
});

describe('the reading script shares', () => {
	afterEach(() => vi.unstubAllGlobals());

	it('follows the phone as it is turned', async () => {
		const heard = new Map<string, (event: { matches: boolean }) => void>();
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: query === PHONE_WIDTH,
			addEventListener: (_name: string, handler: (event: { matches: boolean }) => void) =>
				heard.set(query, handler)
		}));
		vi.resetModules();
		const { phoneWidth } = await import('./phone-width.svelte');
		expect([phoneWidth.yes, phoneWidth.sideways]).toEqual([true, false]);

		heard.get(SIDEWAYS_PHONE)?.({ matches: true });
		expect([phoneWidth.yes, phoneWidth.sideways]).toEqual([true, true]);

		heard.get(PHONE_WIDTH)?.({ matches: false });
		expect(phoneWidth.yes).toBe(false);
	});
});

describe('the stylesheets ask it in the same words', () => {
	/* Being rewritten; each still asks by width alone. */
	const NOT_YET = ['faces/WaitingForYou.svelte', 'organize/CardWall.svelte'];

	it('and no other', () => {
		const asked = readdirSync('src', { recursive: true, encoding: 'utf8' })
			.map((name) => name.replaceAll('\\', '/'))
			.filter((name) => /\.(svelte|css)$/.test(name))
			.filter((name) => !NOT_YET.some((one) => name.endsWith(one)))
			.flatMap((name) =>
				[...readFileSync(join('src', name), 'utf8').matchAll(/^\s*@media ([^{]+?)\s*\{/gm)]
					.map((match) => match[1].replace(/\s+/g, ' '))
					.filter((query) => /76[78]px|\(pointer: coarse\) and/.test(query))
					.map((query) => ({ name, query }))
			);

		expect(asked.length).toBeGreaterThan(80);
		/* The facet columns stack a little wider than a phone, and on every phone. */
		const columns = PHONE_WIDTH.replace('767px', '900px');
		const known = [PHONE_WIDTH, DESK_WIDTH, SIDEWAYS_PHONE, columns];
		expect(asked.filter(({ query }) => !known.includes(query))).toEqual([]);
	});
});
