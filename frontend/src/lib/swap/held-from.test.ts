import { describe, expect, it } from 'vitest';
import { pieceOf, wordsOf } from '$lib/components/common/toast-pieces';
import type { HeldFrom } from '$lib/components/swap/swap';
import { fromWords as piecesOf } from './held-from';

const fromWords = (devices: HeldFrom[]) => wordsOf(piecesOf(devices));

describe('where held faces came from', () => {
	it('names up to three devices, counts more, and says what it always said with none', () => {
		expect(fromWords([])).toBe('from a swap');
		expect(fromWords([{ device: 'abcd1234', name: null }])).toBe('from ABCD-1234');
		expect(fromWords([{ device: 'abcd1234', name: 'Desk' }])).toBe('from Desk (ABCD-1234)');
		expect(
			fromWords([
				{ device: 'a1', name: null },
				{ device: 'b2', name: 'Desk' }
			])
		).toBe('from swaps with A1 and Desk (B2)');
		const many = ['a1', 'b2', 'c3', 'd4'].map((device) => ({ device, name: null }));
		expect(fromWords(many.slice(0, 3))).toBe('from swaps with A1, B2 and C3');
		expect(fromWords(many)).toBe('from swaps with A1, B2 and 2 more devices');
		// The count opens onto the devices it counts.
		expect(wordsOf(piecesOf(many).map(pieceOf)[1].rest)).toBe(', C3 and D4');
	});
});
