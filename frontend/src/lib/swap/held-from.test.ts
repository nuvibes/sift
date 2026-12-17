import { describe, expect, it } from 'vitest';
import { fromWords } from './held-from';

describe('where held faces came from', () => {
	it('names one device, counts more, and says what it always said with none', () => {
		expect(fromWords([])).toBe('from a swap');
		expect(fromWords([{ device: 'abcd1234', name: null }])).toBe('from ABCD-1234');
		expect(fromWords([{ device: 'abcd1234', name: 'Desk' }])).toBe('from Desk (ABCD-1234)');
		expect(
			fromWords([
				{ device: 'a1', name: null },
				{ device: 'b2', name: 'Desk' }
			])
		).toBe('from swaps with 2 devices');
	});
});
