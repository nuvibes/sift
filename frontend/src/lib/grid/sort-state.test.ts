import { describe, expect, it } from 'vitest';

import {
	ARTIST_ORDER,
	DEFAULT_SORT,
	ENTITY_OPINION_SORTS,
	RESHUFFLE,
	RESHUFFLE_OPTION,
	SHUFFLE_SEED_LIMIT,
	SITE_ORDER,
	SORT_OPTIONS,
	UNIVERSAL_SORTS,
	folderOrders,
	mintSeed,
	sortIcon
} from '$lib/grid/sort-state.svelte';
import {
	NOTE_FITS,
	SIMILAR_TO_FILE,
	SIMILAR_TO_WORDS,
	SIMILARITY_NEEDS
} from '$lib/grid/sort-state.svelte';
import { LOOP_SOURCE } from '$lib/grid/grid.svelte';

describe('the orders every wall shares', () => {
	it('are entries taken out of the grid list, not a second copy', () => {
		const COUNTED = new Set(['largest', 'smallest']);
		const SUMMED = new Set(['largest_total', 'smallest_total', 'longest_total', 'shortest_total']);
		for (const shared of UNIVERSAL_SORTS) {
			if (SUMMED.has(shared.value)) continue;
			const grid = SORT_OPTIONS.find((option) => option.value === shared.value);
			expect(grid, `the grid has no order spelled ${shared.value}`).toBeDefined();
			if (!COUNTED.has(shared.value)) expect(shared.label).toBe(grid!.label);
		}
	});

	it('are the eleven that every kind of thing can answer, and only those', () => {
		expect(UNIVERSAL_SORTS.map((one) => one.value)).toEqual([
			'newest',
			'oldest',
			'edited',
			'name_az',
			'name_za',
			'largest',
			'smallest',
			'largest_total',
			'smallest_total',
			'longest_total',
			'shortest_total'
		]);
	});

	it('sum the bytes under a thing under their own words, and never on the file grid', () => {
		expect(UNIVERSAL_SORTS.find((one) => one.value === 'largest_total')?.label).toBe(
			'Largest in total'
		);
		expect(UNIVERSAL_SORTS.find((one) => one.value === 'smallest_total')?.label).toBe(
			'Smallest in total'
		);
		const grid = SORT_OPTIONS.map((one) => one.value as string);
		expect(grid).not.toContain('largest_total');
		expect(sortIcon('largest_total')).toBe('data_usage');
		expect(sortIcon('smallest_total')).toBe('data_usage');
	});

	it('sum the running time under a thing under their own words and the hourglass', () => {
		const label = (key: string) => UNIVERSAL_SORTS.find((one) => one.value === key)?.label;
		expect(label('longest_total')).toBe('Longest in total');
		expect(label('shortest_total')).toBe('Shortest in total');
		expect(SORT_OPTIONS.map((one) => one.value as string)).not.toContain('longest_total');
		expect(sortIcon('longest_total')).toBe('hourglass_arrow_up');
		expect(sortIcon('shortest_total')).toBe('hourglass_arrow_down');
	});

	it('offer Recently edited on every wall, under the one name and the pencil History draws', () => {
		const grid = SORT_OPTIONS.find((one) => one.value === 'edited');
		expect(grid?.label).toBe('Recently edited');
		expect(UNIVERSAL_SORTS.find((one) => one.value === 'edited')?.label).toBe('Recently edited');
		expect(sortIcon('edited')).toBe('edit');
		expect(LOOP_SOURCE.sorts).toContain('edited');
	});

	it('leave duration out, because nothing totals the length behind a person or a tag', () => {
		const values = UNIVERSAL_SORTS.map((one) => one.value);
		expect(values).not.toContain('longest');
		expect(values).not.toContain('shortest');
	});

	it('word the size order for what the wall is actually counting', () => {
		expect(SORT_OPTIONS.find((one) => one.value === 'largest')?.label).toBe('Largest file');
		expect(UNIVERSAL_SORTS.find((one) => one.value === 'largest')?.label).toBe('Most files');
		expect(UNIVERSAL_SORTS.find((one) => one.value === 'smallest')?.label).toBe('Fewest files');
	});

	it('gives every order it offers a mark, and only the two name rows share one', () => {
		for (const option of SORT_OPTIONS) {
			expect(sortIcon(option.value), `${option.value} has no mark`).toBeTruthy();
		}
		for (const option of [...ENTITY_OPINION_SORTS, ...UNIVERSAL_SORTS]) {
			expect(sortIcon(option.value), `${option.value} has no mark`).toBeTruthy();
		}
		expect(sortIcon('name_az')).toBe(sortIcon('name_za'));
	});

	it('gives the orders one wall alone offers a mark too', () => {
		for (const option of [SITE_ORDER, ARTIST_ORDER]) {
			expect(sortIcon(option.value), `${option.value} has no mark`).toBeTruthy();
		}
		expect(sortIcon(ARTIST_ORDER.value)).toBe('person');
	});

	it('draws the four time orders as one family, told apart by shape and by direction', () => {
		expect(sortIcon('newest')).toBe('clock_arrow_up');
		expect(sortIcon('oldest')).toBe('clock_arrow_down');
		expect(sortIcon('longest')).toBe('hourglass_arrow_up');
		expect(sortIcon('shortest')).toBe('hourglass_arrow_down');

		const time = ['newest', 'oldest', 'longest', 'shortest'].map(sortIcon);
		expect(new Set(time).size, 'two time orders share a mark').toBe(4);
	});
});

describe('the orders of a wall of folders', () => {
	it('are the six for an admin, and for a guest the two that need no count or time', () => {
		expect(folderOrders(true).map((one) => one.value)).toEqual([
			'newest',
			'oldest',
			'name_az',
			'name_za',
			'largest',
			'smallest'
		]);
		expect(folderOrders(false).map((one) => one.value)).toEqual(['name_az', 'name_za']);
	});
});

describe('the orders that need an opinion', () => {
	it('are declared once, beside the universal six, rather than in each wall', () => {
		expect(ENTITY_OPINION_SORTS.map((one) => one.value)).toEqual(['favorite', 'rating']);
	});

	it('are taken from the file grid, so Browse and every wall say them in one string', () => {
		for (const opinion of ENTITY_OPINION_SORTS) {
			const grid = SORT_OPTIONS.find((one) => one.value === opinion.value);
			expect(grid?.label, `the grid has no ${opinion.value}`).toBe(opinion.label);
		}
		expect(ENTITY_OPINION_SORTS.map((one) => one.label)).toEqual([
			'Favorites first',
			'Highest rated'
		]);
	});

	it('are kept out of the universal list, since a wall with no opinions cannot answer them', () => {
		const universal = UNIVERSAL_SORTS.map((one) => one.value);
		for (const opinion of ENTITY_OPINION_SORTS) expect(universal).not.toContain(opinion.value);
	});
});

describe('the whole list', () => {
	it('spells each order once', () => {
		const values = SORT_OPTIONS.map((one) => one.value);
		expect(new Set(values).size).toBe(values.length);
	});

	it('offers no two orders under one label', () => {
		const labels = SORT_OPTIONS.map((one) => one.label);
		expect(new Set(labels).size).toBe(labels.length);
	});

	it('contains the order the grid opens on', () => {
		expect(SORT_OPTIONS.map((one) => one.value)).toContain(DEFAULT_SORT);
	});
});

describe('asking to be shuffled again', () => {
	it('is not an order, so no list of orders carries it', () => {
		expect(SORT_OPTIONS.map((one) => one.value)).not.toContain(RESHUFFLE);
		expect(UNIVERSAL_SORTS.map((one) => one.value)).not.toContain(RESHUFFLE);
		expect(RESHUFFLE_OPTION.value).toBe(RESHUFFLE);
	});

	it('is a row the chooser PRESSES rather than one it keeps', () => {
		expect(RESHUFFLE_OPTION.action).toBe(true);
		expect(SORT_OPTIONS.some((one) => 'action' in one)).toBe(false);
	});

	it('wears the same mark as the order it repeats, because it IS that order', () => {
		expect(sortIcon(RESHUFFLE)).toBe(sortIcon('random'));
	});

	it('mints a whole number inside the space the server folds onto', () => {
		for (let press = 0; press < 200; press += 1) {
			const seed = mintSeed();
			expect(Number.isInteger(seed)).toBe(true);
			expect(seed).toBeGreaterThanOrEqual(0);
			expect(seed).toBeLessThan(SHUFFLE_SEED_LIMIT);
		}
	});
});

describe('the words under Similarity', () => {
	it('each fit one line of the Sort menu', () => {
		for (const note of [SIMILAR_TO_WORDS, SIMILAR_TO_FILE, SIMILARITY_NEEDS]) {
			expect(note.length, note).toBeLessThanOrEqual(NOTE_FITS);
		}
	});
});
