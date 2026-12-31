import { describe, expect, it } from 'vitest';

import { heardWidth, widened } from './shuffle-width';

type Answered = Parameters<typeof heardWidth>[1];

function page(width: number | null): Answered {
	return { items: [], total: 0, limit: 60, offset: 0, shuffle_width: width } as unknown as Answered;
}

/*
 * A shuffle's width follows the library, so a walk whose later pages took the width as it stands
 * would be a different permutation once files arrived: rows repeated and rows lost. The first
 * answer's width is sent back with the seed on every later ask.
 */
describe('the width a shuffle is walked at', () => {
	it('is sent with every later ask of the same shuffle, as the first page said it', () => {
		const query = { sort: 'random', seed: '101' };
		expect(widened({ ...query, offset: 0 })).toEqual({ ...query, offset: 0 });
		heardWidth(query, page(12));
		expect(widened({ ...query, offset: 60 })).toEqual({
			...query,
			offset: 60,
			shuffle_width: '12'
		});
		expect(widened({ ...query, from: 'F1', limit: 1 })).toMatchObject({ shuffle_width: '12' });
	});

	it('is the first answer for a seed, not a later one', () => {
		const query = { sort: 'random', seed: '202' };
		heardWidth(query, page(9));
		heardWidth(query, page(14));
		expect(widened(query)).toMatchObject({ shuffle_width: '9' });
	});

	it('goes with its seed alone, and never with another order', () => {
		heardWidth({ sort: 'random', seed: '303' }, page(10));
		expect(widened({ sort: 'random', seed: '304' })).toEqual({ sort: 'random', seed: '304' });
		expect(widened({ sort: 'newest', seed: '303' })).toEqual({ sort: 'newest', seed: '303' });
		heardWidth({ sort: 'random', seed: '305' }, page(null));
		expect(widened({ sort: 'random', seed: '305' })).toEqual({ sort: 'random', seed: '305' });
	});
});
