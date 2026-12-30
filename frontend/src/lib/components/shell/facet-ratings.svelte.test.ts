/* The Rating column: a row for each star drawn, over the ratings out of ten that draw it. */
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: vi.fn(async () => new Map()),
	saveSettings: vi.fn(),
	onSettingsSaved: vi.fn()
}));

import { ratingScale } from '$lib/library/rating.svelte';
import { taken } from '$lib/search/query-parts';
import { drawnRows, facetParams, facetValueLabel } from './facet-labels';
import { asCounted, pick, stanceOf } from './filter-bar.svelte';
import type { Narrowing } from './screen-bar.svelte';

afterEach(() => ratingScale.forget());

/* A different power of two under each stored value, so a sum names exactly what it added. */
const row = (value: string, count: number) => ({ value, count, label: null });
const STORED = Array.from({ length: 10 }, (_, at) => row(String(at + 1), 2 ** at));
const rows = () => drawnRows('rating', [row('none', 5000), ...STORED]);

function address(query = ''): Narrowing & { now: URLSearchParams } {
	const held = {
		now: new URLSearchParams(query),
		read: () => new URLSearchParams(held.now),
		write: (next: URLSearchParams) => void (held.now = next)
	};
	return held;
}

describe('the rows', () => {
	it('are five at five stars, each the sum of the two ratings drawn as it', () => {
		expect(rows()).toEqual([
			row('none', 5000),
			row('1..2', 1 + 2),
			row('3..4', 4 + 8),
			row('5..6', 16 + 32),
			row('7..8', 64 + 128),
			row('9..10', 256 + 512)
		]);
		const said = rows().map((one) => facetValueLabel('rating', one.value));
		expect(said.slice(1)).toEqual(['1 star', '2 stars', '3 stars', '4 stars', '5 stars']);
	});

	it('are ten at ten stars, as they came', () => {
		ratingScale.stars = 10;
		expect(rows()).toEqual([row('none', 5000), ...STORED]);
		expect(facetValueLabel('rating', '3')).toBe('3 stars');
	});

	it('stand for the whole star where only one of its ratings was given', () => {
		expect(drawnRows('rating', [row('3', 7)])).toEqual([row('3..4', 7)]);
	});

	it('are left alone in every other column', () => {
		expect(drawnRows('o_count', STORED)).toBe(STORED);
	});
});

describe('a tick', () => {
	it('asks for both ratings of its star, and the row and the chip say the same', () => {
		const where = address();
		pick('asset', 'rating', '3..4', undefined, where);
		expect(where.now.get('rating')).toBe('3..4');
		expect(stanceOf('rating', '3..4', where)).toBe('on');
		expect(
			taken(where.now.get('rating')!).values.map((one) => facetValueLabel('rating', one))
		).toEqual(['2 stars']);
	});

	it('is sent to a wall of things as each rating, the only form those routes read', () => {
		const held = new URLSearchParams('rating=3..4&rating=-9..10&rating=none');
		const sent = ['3', '4', '-9', '-10', 'none'];
		expect(facetParams('person', held as never)).toEqual({ rating: sent });
		expect(asCounted('person', { rating: ['3..4', '-9..10', 'none'] })).toEqual({ rating: sent });
		expect(asCounted('tag', { rating: '3..4' })).toEqual({ rating: ['3', '4'] });
		expect(asCounted('asset', { rating: '3..4' }), 'files read the range').toEqual({
			rating: '3..4'
		});
	});
});

describe('a filter kept before, on one rating', () => {
	it('says exactly what it filters to, and leaves the row of the whole star unticked', () => {
		const where = address('rating=3');
		expect(stanceOf('rating', '3..4', where)).toBe('off');
		expect(facetValueLabel('rating', '3')).toBe('1.5 stars');
		expect(facetValueLabel('rating', '4')).toBe('exactly 2 stars');
		expect(facetValueLabel('rating', '2')).toBe('exactly 1 star');
	});

	it('is read on the other scale once the scale is changed', () => {
		ratingScale.stars = 10;
		expect(facetValueLabel('rating', '3..4')).toBe('3 to 4 stars');
	});
});
