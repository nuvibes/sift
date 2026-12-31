import { describe, expect, it } from 'vitest';

import { cardsSaid, declaredWhy, whyNot } from './filter-types';

describe("a count of a wall's cards", () => {
	it('is in the noun of the wall, one of them or many', () => {
		expect(cardsSaid('person', 1)).toBe('1 Person');
		expect(cardsSaid('person', 0)).toBe('0 People');
		expect(cardsSaid('site', 2)).toBe('2 Sites');
		expect(cardsSaid('asset', 1204)).toBe(`${(1204).toLocaleString()} files`);
	});
});

describe('why a wall does not offer a filter', () => {
	it("is the wall's own reason where it has one", () => {
		expect(declaredWhy('tag', 'tags')).toBe('use the Part of filter for Tags instead');
		expect(whyNot('tag', 'tags')).toBe('use the Part of filter for Tags instead');
	});

	it('is what the filter describes where the wall has none', () => {
		expect(declaredWhy('tag', 'hair')).toBeUndefined();
		expect(whyNot('tag', 'hair')).toBe('describes files and People, not Tags');
	});
});
