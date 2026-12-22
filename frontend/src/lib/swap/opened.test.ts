import { beforeEach, describe, expect, it } from 'vitest';

import { forgetOpened, MOST_OPENED, noteOpened, openedSwaps } from './opened';

const KEY = 'sift.swaps.opened';

beforeEach(() => localStorage.clear());

describe('the swaps this browser opened', () => {
	it('keeps the newest first, each once', () => {
		noteOpened('A1');
		noteOpened('B2');
		noteOpened('A1');
		expect(openedSwaps()).toEqual(['A1', 'B2']);
	});

	it('keeps no more than the most, dropping the oldest', () => {
		for (let at = 0; at <= MOST_OPENED; at += 1) noteOpened(`S${at}`);
		const kept = openedSwaps();
		expect(kept).toHaveLength(MOST_OPENED);
		expect(kept[0]).toBe(`S${MOST_OPENED}`);
		expect(kept).not.toContain('S0');
		/* What is stored is capped too, not only what is read back. */
		expect(JSON.parse(localStorage.getItem(KEY) ?? '[]')).toHaveLength(MOST_OPENED);
	});

	it('forgets one, and keeps nothing stored once none are left', () => {
		noteOpened('A1');
		noteOpened('B2');
		forgetOpened('A1');
		expect(openedSwaps()).toEqual(['B2']);
		forgetOpened('B2');
		expect(localStorage.getItem(KEY)).toBeNull();
	});

	it('reads nothing from what is not a list of ids', () => {
		localStorage.setItem(KEY, '{"a":1}');
		expect(openedSwaps()).toEqual([]);
		localStorage.setItem(KEY, 'not json');
		expect(openedSwaps()).toEqual([]);
		localStorage.setItem(KEY, JSON.stringify(['A1', 7, '../x', 'B2']));
		expect(openedSwaps()).toEqual(['A1', 'B2']);
		noteOpened('../x');
		expect(openedSwaps()).toEqual(['A1', 'B2']);
	});
});
