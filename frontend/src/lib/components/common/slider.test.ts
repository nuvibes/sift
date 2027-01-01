import { describe, expect, it } from 'vitest';
import { alongTrack, fractionAt } from './slider';

function fractionIn(expression: string): number {
	const found = /\*\s*([0-9.]+)\s*\)$/.exec(expression.trim());
	if (!found) throw new Error(`no fraction in ${expression}`);
	return Number(found[1]);
}

describe('where a moment sits along a track', () => {
	it('leaves room for half a handle at each end', () => {
		expect(alongTrack(0)).toContain('var(--slider-thumb) / 2');
		expect(alongTrack(0)).toContain('100% - var(--slider-thumb)');
	});

	it('carries the fraction it was given', () => {
		expect(fractionIn(alongTrack(0))).toBe(0);
		expect(fractionIn(alongTrack(0.25))).toBe(0.25);
		expect(fractionIn(alongTrack(1))).toBe(1);
	});

	it('refuses to place anything off either end of the track', () => {
		expect(fractionIn(alongTrack(-0.5))).toBe(0);
		expect(fractionIn(alongTrack(1.5))).toBe(1);
	});
});

describe('reading a moment back off the track', () => {
	it('is the inverse of placing one', () => {
		expect(fractionAt(6, 600, 12)).toBeCloseTo(0);
		expect(fractionAt(300, 600, 12)).toBeCloseTo(0.5);
		expect(fractionAt(594, 600, 12)).toBeCloseTo(1);
	});

	it('reads the ends of the track as the ends of the file', () => {
		expect(fractionAt(0, 600, 12)).toBe(0);
		expect(fractionAt(600, 600, 12)).toBe(1);
	});

	it('answers nothing rather than dividing by nothing on a track with no width', () => {
		expect(fractionAt(50, 12, 12)).toBe(0);
		expect(fractionAt(50, 0, 12)).toBe(0);
	});
});
