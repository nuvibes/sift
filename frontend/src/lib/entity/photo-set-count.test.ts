import { describe, expect, it } from 'vitest';

import { setCountSaid } from './photo-set-count';

describe("a Photo Set's count", () => {
	it('says how far a set being filled has come, and never its size until it is full', () => {
		const filling = { item_count: 1200, size_bytes: 5_000_000, filling: { done: 1200, of: 6000 } };
		expect(setCountSaid(filling)).toBe('1,200 of 6,000 pictures added');
		expect(setCountSaid({ item_count: 2, size_bytes: null, filling: null })).toBe('2 pictures');
	});
});
