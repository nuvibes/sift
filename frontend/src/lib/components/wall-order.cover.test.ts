/* The order a wall asks for, held to the ones its source understands. */
import { afterEach, expect, it, vi } from 'vitest';
import type { RowSource } from '$lib/grid/grid.svelte';
import { DEFAULT_SORT, gridSort } from '$lib/grid/sort-state.svelte';
import { WallOrder } from './wall-order.svelte';

const mocks = vi.hoisted(() => ({ url: new URL('http://sift.test/browse') }));

vi.mock('$app/state', () => ({
	page: {
		get url() {
			return mocks.url;
		}
	}
}));

afterEach(() => {
	gridSort.set(DEFAULT_SORT);
});

const wall = (sorts: string[] | null) =>
	new WallOrder({
		query: () => ({}),
		source: () => ({ sorts }) as unknown as RowSource,
		fixedSort: () => undefined,
		pinnable: () => false
	});

it('is the one chosen where the source has it', () => {
	gridSort.set('largest');

	expect(wall(['largest', DEFAULT_SORT]).fullQuery.sort).toBe('largest');
});

it('is newest first where the one chosen elsewhere means nothing here', () => {
	gridSort.set('largest');

	expect(wall(['name_az', DEFAULT_SORT]).fullQuery.sort).toBe(DEFAULT_SORT);
});

it('is the first the source has where it has not even that', () => {
	gridSort.set('largest');
	const order = wall(['name_az']);

	expect(order.sortOptions.map((one) => one.value)).toEqual(['name_az']);
	expect(order.fullQuery.sort).toBe('name_az');
});

it("says which filter is the page's own, beside what the address chose", () => {
	mocks.url = new URL('http://sift.test/people/ada?tags=beach');
	const order = new WallOrder({
		query: () => ({ people: 'ada' }),
		source: () => ({ sorts: null, filterable: true }) as unknown as RowSource,
		fixedSort: () => undefined,
		pinnable: () => false
	});
	expect(order.fullQuery).toMatchObject({ people: 'ada', tags: 'beach', own: 'people' });
	// A filter saved there says so on Browse too.
	mocks.url = new URL('http://sift.test/browse?people=ada&tags=beach&own=people');
	const browse = new WallOrder({
		query: () => ({}),
		source: () => ({ sorts: null, filterable: true }) as unknown as RowSource,
		fixedSort: () => undefined,
		pinnable: () => false
	});
	expect(browse.fullQuery).toMatchObject({ people: 'ada', tags: 'beach', own: 'people' });
	expect(wall(null).fullQuery).not.toHaveProperty('own');
	mocks.url = new URL('http://sift.test/browse');
});
