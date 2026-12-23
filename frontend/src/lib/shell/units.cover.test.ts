// SPDX-License-Identifier: AGPL-3.0-or-later
/* A number typed in another unit, taken back to the one it is stored in. */
import { expect, it } from 'vitest';
import { fromRung, ladderFor, toRung } from './units';

it('stores what was typed in the larger unit as the stored unit counts it', () => {
	const [, hours] = ladderFor('min');
	expect(fromRung(1.5, hours)).toBe(90);
	const [, faster] = ladderFor('KB/s');
	expect(fromRung(2.25, faster)).toBe(2250);
});

it('keeps a small number typed on a large unit rather than making it zero', () => {
	const [, weeks] = ladderFor('days');
	expect(fromRung(0.1, weeks)).toBe(1);
});

it('stores whole numbers only, in the unit it is stored in too', () => {
	const [days] = ladderFor('days');
	expect(fromRung(3.6, days)).toBe(4);
});

it('gives back the stored number it was shown from', () => {
	const [, minutes, hours] = ladderFor('sec');
	expect(fromRung(toRung(90, minutes), minutes)).toBe(90);
	expect(fromRung(toRung(5400, hours), hours)).toBe(5400);
});
