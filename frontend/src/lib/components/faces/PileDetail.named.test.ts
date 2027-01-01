import { describe, expect, it } from 'vitest';

import { namedSaid } from './PileDetail.svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';

const WREN = { id: 'p1', name: 'Wren Halloway' };

describe('the sentence after naming faces', () => {
	it('says how many were added and to whom', () => {
		expect(wordsOf(namedSaid(4, WREN))).toBe('4 faces have been added to Wren Halloway');
		expect(wordsOf(namedSaid(1_204, WREN))).toBe('1,204 faces have been added to Wren Halloway');
		expect(wordsOf(namedSaid(1, WREN))).toBe('That face has been added to Wren Halloway');
		expect(namedSaid(4, WREN)).toContainEqual({ text: 'Wren Halloway', kind: 'person', id: 'p1' });
	});

	it('says the count alone where the answer gives no name', () => {
		expect(namedSaid(4, null)).toBe('4 faces have been named');
		expect(namedSaid(1, undefined)).toBe('That face has been named');
	});
});
