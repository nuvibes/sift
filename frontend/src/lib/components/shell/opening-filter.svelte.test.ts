import { afterEach, describe, expect, it, vi } from 'vitest';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import { isAWall, OpeningFilter } from './opening-filter.svelte';

const WOMEN = { id: 'k1', name: 'Women', query: 'gender=female', kind: 'person', opens_with: true };
const BEACH = { id: 'k2', name: 'Beach', query: 'tags=beach', kind: 'asset' };

function kept(items: (typeof WOMEN | typeof BEACH)[]) {
	savedSearches.items = items;
	savedSearches.loaded = true;
}

afterEach(() => {
	savedSearches.items = [];
	savedSearches.loaded = false;
	vi.restoreAllMocks();
});

const arrive = (over: Partial<Parameters<OpeningFilter['seen']>[0]> = {}) => ({
	path: '/people',
	wall: true,
	kind: 'person',
	filtered: false,
	...over
});

describe('the filter a wall opens with', () => {
	it('is put on once as its wall is arrived at unfiltered, and not again after a clear', () => {
		kept([WOMEN, BEACH]);
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive());
		// Before the address it wrote has landed, and after the person clears it.
		opening.seen(arrive());
		opening.seen(arrive({ filtered: true }));
		opening.seen(arrive());
		expect(apply.mock.calls).toEqual([['gender=female']]);

		opening.seen(arrive({ path: '/browse', kind: 'asset' }));
		opening.seen(arrive());
		expect(apply).toHaveBeenCalledTimes(2);
	});

	it('leaves an address that already filters, and a wall with none set', () => {
		kept([WOMEN, BEACH]);
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive({ filtered: true }));
		opening.seen(arrive({ filtered: false }));
		opening.seen(arrive({ path: '/browse', kind: 'asset' }));
		expect(apply).not.toHaveBeenCalled();
	});

	it("waits for the saved filters, and never touches a thing's own page", () => {
		const ensure = vi.spyOn(savedSearches, 'ensure').mockResolvedValue();
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive({ path: '/people/p1', wall: false }));
		expect(ensure).not.toHaveBeenCalled();
		opening.seen(arrive());
		expect(ensure).toHaveBeenCalled();
		kept([WOMEN]);
		opening.seen(arrive());
		expect(apply).toHaveBeenCalledWith('gender=female');
	});

	it("counts a wall the query language filters, never a thing's page or a Theater cell", () => {
		expect(isAWall({ filterable: true })).toBe(true);
		expect(isAWall({ filterable: true, query: { people: 'p1' } })).toBe(false);
		expect(isAWall({ filterable: true, narrowing: {} })).toBe(false);
		expect(isAWall({ filterable: 'Nothing to filter on this screen' })).toBe(false);
	});
});
