import { afterEach, describe, expect, it, vi } from 'vitest';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import { OpeningFilter, wallOf } from './opening-filter.svelte';

const WOMEN = {
	id: 'k1',
	name: 'Women',
	query: 'gender=female',
	kind: 'person',
	opens_wall: 'person'
};
const BEACH = { id: 'k2', name: 'Beach', query: 'tags=beach', kind: 'asset' };
const LIKED = {
	id: 'k3',
	name: 'Liked',
	query: 'rating=5',
	kind: 'asset',
	opens_wall: 'favorites'
};

function kept(items: (typeof WOMEN | typeof BEACH | typeof LIKED)[]) {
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
	wall: 'person' as string | null,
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

		opening.seen(arrive({ path: '/browse', wall: 'browse' }));
		opening.seen(arrive());
		expect(apply).toHaveBeenCalledTimes(2);
	});

	it('leaves an address that already filters, and a wall with none set', () => {
		kept([WOMEN, BEACH]);
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive({ filtered: true }));
		opening.seen(arrive({ filtered: false }));
		opening.seen(arrive({ path: '/browse', wall: 'browse' }));
		expect(apply).not.toHaveBeenCalled();
	});

	it("waits for the saved filters, and never touches a thing's own page", () => {
		const ensure = vi.spyOn(savedSearches, 'ensure').mockResolvedValue();
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive({ path: '/people/p1', wall: null }));
		expect(ensure).not.toHaveBeenCalled();
		opening.seen(arrive());
		expect(ensure).toHaveBeenCalled();
		kept([WOMEN]);
		opening.seen(arrive());
		expect(apply).toHaveBeenCalledWith('gender=female');
	});

	it('opens each wall of files with its own, and another wall of files with none', () => {
		kept([WOMEN, BEACH, LIKED]);
		const apply = vi.fn();
		const opening = new OpeningFilter(apply);
		opening.seen(arrive({ path: '/favorites', wall: 'favorites' }));
		opening.seen(arrive({ path: '/loops', wall: 'loops' }));
		expect(apply.mock.calls).toEqual([['rating=5']]);
	});

	it("names a wall by its page, never a thing's page, a Theater cell or the page just left", () => {
		expect(wallOf('/people', { filterable: true, subject: 'person' })).toBe('person');
		// A wall of files publishes what it is as a question of its own: still a wall.
		expect(wallOf('/favorites', { filterable: true })).toBe('favorites');
		expect(wallOf('/browse', { filterable: true })).toBe('browse');
		expect(
			wallOf('/browse', {
				filterable: "Folders can't be filtered. Open a folder to filter its files."
			})
		).toBeNull();
		expect(wallOf('/people/p1', { filterable: true })).toBeNull();
		expect(wallOf('/theater', { filterable: true, narrowing: {} })).toBeNull();
		expect(wallOf('/favorites', { filterable: true, narrowing: {} })).toBeNull();
		// The address has moved on to Favorites while People still describes the screen.
		expect(wallOf('/favorites', { filterable: true, subject: 'person' })).toBeNull();
	});
});
