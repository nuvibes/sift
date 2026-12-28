/* Which taps are counted together. */
import { expect, it } from 'vitest';

import { TAP_AGAIN_MS, Taps } from './taps';

const tap = (timeStamp: number, clientX = 100, clientY = 100) => ({ timeStamp, clientX, clientY });

it('counts taps that keep coming at one place', () => {
	const taps = new Taps();
	expect([0, 200, 200 + TAP_AGAIN_MS].map((at) => taps.count(tap(at)))).toEqual([1, 2, 3]);
});

it('begins again after a pause, or at another place', () => {
	const taps = new Taps();
	taps.count(tap(0));
	expect(taps.count(tap(TAP_AGAIN_MS + 1))).toBe(1);
	expect(taps.count(tap(TAP_AGAIN_MS + 50, 200))).toBe(1);
	expect(taps.count(tap(TAP_AGAIN_MS + 99, 200))).toBe(2);
});
