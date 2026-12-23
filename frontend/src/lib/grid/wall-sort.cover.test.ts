// SPDX-License-Identifier: AGPL-3.0-or-later
/* The order a wall opens in, beside the one it was last left in. */
import { afterEach, expect, it } from 'vitest';
import { WallSort } from './wall-sort.svelte';

const KEY = 'sift.sort.dunes';
const ORDERS = ['name_az', 'newest', 'most_files'];

afterEach(() => localStorage.clear());

it('still answers with its own first order after another was chosen, and after a reload', () => {
	const sort = new WallSort(KEY, 'name_az', ORDERS);
	sort.set('newest');
	expect([sort.value, sort.fallback]).toEqual(['newest', 'name_az']);

	const again = new WallSort(KEY, 'name_az', ORDERS);
	expect([again.value, again.fallback]).toEqual(['newest', 'name_az']);
});

it('keeps the order it is in when asked for one this wall does not have', () => {
	const sort = new WallSort(KEY, 'name_az', ORDERS);
	sort.set('newest');
	sort.set('by_colour');
	expect(sort.value).toBe('newest');
	expect(new WallSort(KEY, 'most_files', ['name_az', 'most_files']).value).toBe('most_files');
});
