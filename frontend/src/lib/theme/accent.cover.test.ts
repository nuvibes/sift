// SPDX-License-Identifier: AGPL-3.0-or-later
/* An accent on grounds no shipped base has: where a floor cannot be met, the closest is worn. */
import { expect, it } from 'vitest';

import { accentFamily, contrast } from './accent';

/** A gray or a colour from its channels, 0..255. */
const hex = (...channels: number[]) =>
	'#' + channels.map((one) => one.toString(16).padStart(2, '0')).join('');
const gray = (level: number) => hex(level, level, level);
const rgb = (value: string) =>
	[1, 3, 5].map((at) => parseInt(value.slice(at, at + 2), 16) / 255) as [number, number, number];

const PICKED = hex(60, 110, 220);
const WHITE = gray(255);

it('shares the shortfall where white text and the canvas cannot both be satisfied', () => {
	const canvas = gray(58);
	const { accent } = accentFamily(PICKED, { canvas, surface3: gray(20), surface4: gray(30) });
	const words = contrast(rgb(WHITE), rgb(accent)) / 4.5;
	const marker = contrast(rgb(accent), rgb(canvas)) / 3;
	expect(Math.min(words, marker)).toBeLessThan(1);
	expect(Math.min(words, marker)).toBeGreaterThan(0.9);
	expect(Math.abs(words - marker)).toBeLessThan(0.03);
});

it('writes in white where no shade of the colour can be read on the card', () => {
	const { text } = accentFamily(PICKED, {
		canvas: gray(0),
		surface3: gray(119),
		surface4: gray(136)
	});
	expect(text).toBe(WHITE);
});

it('reads a ground written in three digits as the same colour written in six', () => {
	const grounds = { surface3: gray(20), surface4: gray(30) };
	const short = '#' + '1'.repeat(3);
	expect(accentFamily(PICKED, { canvas: short, ...grounds })).toEqual(
		accentFamily(PICKED, { canvas: gray(17), ...grounds })
	);
});
