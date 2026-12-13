/* The live matrix as data: every screen is listed once, and every thing a screen shows is one the
 * server rings a bell for, so a row can never ask a screen to hear nothing. */

import { describe, expect, it } from 'vitest';

import { LIVE_MATRIX, THING_BELLS } from './live-matrix';

const SOURCES = import.meta.glob(['/src/**/*.svelte', '/src/**/*.ts', '!/src/**/*.test.ts']);

describe('the live matrix', () => {
	it('lists each screen once', () => {
		const screens = LIVE_MATRIX.map((row) => row.screen);
		expect(new Set(screens).size).toBe(screens.length);
	});

	it('names a file that exists for what draws each screen and what keeps it', () => {
		const missing = LIVE_MATRIX.flatMap((row) => [row.file, ...(row.via ?? [])]).filter(
			(file) => !(`/src/${file}` in SOURCES)
		);
		expect(missing).toEqual([]);
	});

	it('has a bell for everything a screen shows or owes', () => {
		const silent = LIVE_MATRIX.flatMap((row) =>
			[...row.shows, ...(row.owes ?? [])].filter((thing) => THING_BELLS[thing].length === 0)
		);
		expect(silent).toEqual([]);
	});
});
