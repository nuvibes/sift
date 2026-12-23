import { beforeEach, expect, it, vi } from 'vitest';

const kept = vi.hoisted(() => new Map<string, readonly string[]>());
vi.mock('$lib/shell/interface-state.svelte', () => ({
	pinnedFilterTypes: (wall: string) => [...(kept.get(wall) ?? [])],
	rememberPinnedFilterTypes: (wall: string, keys: readonly string[]) => kept.set(wall, keys)
}));

import { filterPins } from './filter-pins';

const OPTIONS = ['tags', 'rating', 'added'].map((value) => ({ value }));

beforeEach(() => kept.clear());

it('pins to the end of the wall it is on, leads the list with them, and takes one out again', () => {
	const files = filterPins('asset');
	files.toggle('added');
	files.toggle('rating');

	expect(kept.get('asset')).toEqual(['added', 'rating']);
	expect(files.pinned('added')).toBe(true);
	expect(files.pinned('tags')).toBe(false);
	expect(files.order(OPTIONS).map((one) => one.value)).toEqual(['added', 'rating', 'tags']);

	files.toggle('added');
	expect(files.pinned('added')).toBe(false);
	expect(files.order(OPTIONS).map((one) => one.value)).toEqual(['rating', 'tags', 'added']);
});

it("leaves another wall's pins alone", () => {
	filterPins('asset').toggle('rating');

	expect(filterPins('person').pinned('rating')).toBe(false);
	expect(filterPins('person').order(OPTIONS)).toEqual(OPTIONS);
});
