import { beforeEach, expect, it, vi } from 'vitest';

const kept = vi.hoisted(() => ({ pins: [] as readonly string[] }));
vi.mock('$lib/shell/interface-state.svelte', () => ({
	pinnedFilterTypes: () => [...kept.pins],
	rememberPinnedFilterTypes: (keys: readonly string[]) => (kept.pins = keys)
}));

import { filterPins } from './filter-pins';

const OPTIONS = ['tags', 'rating', 'added'].map((value) => ({ value }));

beforeEach(() => (kept.pins = []));

it('pins to the end, leads the list with them, and takes one out again', () => {
	const files = filterPins();
	files.toggle('added');
	files.toggle('rating');

	expect(kept.pins).toEqual(['added', 'rating']);
	expect(files.pinned('added')).toBe(true);
	expect(files.pinned('tags')).toBe(false);
	expect(files.order(OPTIONS).map((one) => one.value)).toEqual(['added', 'rating', 'tags']);

	files.toggle('added');
	expect(files.pinned('added')).toBe(false);
	expect(files.order(OPTIONS).map((one) => one.value)).toEqual(['rating', 'tags', 'added']);
});

it('is the same list on every page, and skips a pin a page does not offer', () => {
	filterPins().toggle('rating');
	filterPins().toggle('duration');

	expect(filterPins().pinned('rating')).toBe(true);
	expect(
		filterPins()
			.order(OPTIONS)
			.map((one) => one.value)
	).toEqual(['rating', 'tags', 'added']);
});
