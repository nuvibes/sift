import { describe, expect, it } from 'vitest';
import { ASPECTS, DEFAULT_ASPECT, aspectLabel, isAspect, ratioOf } from './aspects';

describe('what a shape means', () => {
	it('gives Dynamic no ratio at all, because there is no number to give', () => {
		expect(ratioOf('dynamic')).toBeNull();
	});

	it('gives every other shape the ratio its name says', () => {
		expect(ratioOf('wide')).toBeCloseTo(16 / 9);
		expect(ratioOf('tall')).toBeCloseTo(9 / 16);
		expect(ratioOf('square')).toBe(1);
	});

	it('opens on the wall Sift shipped with', () => {
		expect(DEFAULT_ASPECT).toBe('dynamic');
		expect(ASPECTS[0].id).toBe('dynamic');
	});
});

describe('a word out of the database', () => {
	it('is taken when this version knows it', () => {
		for (const one of ASPECTS) expect(isAspect(one.id)).toBe(true);
	});

	it('is refused when it is not one of ours', () => {
		expect(isAspect('anamorphic')).toBe(false);
		expect(isAspect('')).toBe(false);
		expect(isAspect(null)).toBe(false);
		expect(isAspect(16 / 9)).toBe(false);
	});

	it('falls back to a name rather than showing an empty label', () => {
		expect(aspectLabel('anamorphic' as never)).toBe('Dynamic');
	});
});
