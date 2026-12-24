// SPDX-License-Identifier: AGPL-3.0-or-later
/* The panel's count is the server's: `tests/gates/test_filters_are_counted_alike.py` runs the same
   cases through the server's own parser. */
import { expect, it } from 'vitest';

import cases from './filter-count-cases.json';
import { filtersFull, filtersIn } from './filter-limit';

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

it('names the number the server gave', () => {
	expect(filtersFull(7)).toBe(
		"You've reached the 7 filters a search can hold, so remove a filter to add another."
	);
});
