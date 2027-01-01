import { describe, expect, it } from 'vitest';
import { marks } from './search-marks';

const shown = (text: string, needle: string) =>
	marks(text, needle)
		.map((part) => (part.hit ? `[${part.text}]` : part.text))
		.join('');

describe('marking what was typed inside a suggestion', () => {
	it('marks the middle of a name, which is where this list matches', () => {
		expect(shown('Reya Solberg', 'solb')).toBe('Reya [Solb]erg');
	});

	it('keeps the capitals the name already had, rather than the typed ones', () => {
		expect(shown('Reya Solberg', 'reya')).toBe('[Reya] Solberg');
	});

	it('marks every occurrence, not the first', () => {
		expect(shown('banana', 'an')).toBe('b[an][an]a');
	});

	it('marks nothing when nothing was typed', () => {
		expect(marks('tags:', '')).toEqual([{ text: 'tags:', hit: false }]);
		expect(marks('tags:', '   ')).toEqual([{ text: 'tags:', hit: false }]);
	});

	it('marks nothing when the row matched on something this does not know about', () => {
		expect(marks('Hollowgrain', 'redgifs')).toEqual([{ text: 'Hollowgrain', hit: false }]);
	});

	it('marks the whole of it when the whole of it was typed', () => {
		expect(shown('beach', 'beach')).toBe('[beach]');
	});

	it('ignores the space either side of what was typed', () => {
		expect(shown('beach party', ' party ')).toBe('beach [party]');
	});
});
