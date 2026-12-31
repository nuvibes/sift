// SPDX-License-Identifier: AGPL-3.0-or-later
/* The panel's count is the server's: `tests/gates/test_filters_are_counted_alike.py` runs the same
   cases through the server's own parser. */
import { expect, it } from 'vitest';

import cases from './filter-count-cases.json';
import { filtersFull, filtersIn, ownFilter } from './filter-limit';

function read(query: string): Record<string, string[]> {
	const out: Record<string, string[]> = {};
	for (const [name, value] of new URLSearchParams(query)) (out[name] ??= []).push(value);
	return out;
}

it.each(cases)('counts $name', ({ query, filters }) => {
	expect(filtersIn(read(query), 0)).toBe(filters);
});

it('adds the filters typed among the words', () => {
	expect(filtersIn({ tags: 'beach' }, 3)).toBe(4);
});

it('counts one History line once, and a blank one never', () => {
	expect(filtersIn({ filed: ['a', ' a ', '', 'b'] }, 0)).toBe(2);
});

it.each([
	['a person', { people: 'ada' }, {}, 'people'],
	['Favorites', { fav: 'yes' }, { tags: 'beach' }, 'fav'],
	['a Photo Set', { photo_sets: 'one', photo_set: 'one' }, {}, 'photo_sets'],
	['a person, with another chosen', { people: 'ada' }, { people: 'grace' }, 'people'],
	['an open folder, with what was chosen', { tags: 'a|b', in: 'one' }, { tags: 'a|b' }, 'in'],
	['Browse', {}, { tags: 'beach' }, undefined],
	['Browse asking its own address', { tags: 'beach' }, { tags: 'beach' }, undefined],
	['Browse, with a filter given twice', { tags: 'b' }, { tags: ['a', 'b'] }, undefined],
	['Hidden', { hidden: 'true' }, {}, undefined]
])('tells %s apart from what was chosen there', (_page, query, chosen, own) => {
	expect(ownFilter(query as Record<string, string>, chosen).own).toBe(own);
});

it('names the number the server gave', () => {
	expect(filtersFull(7)).toBe(
		"You've reached the 7 filters a search can hold, so remove a filter to add another."
	);
});
