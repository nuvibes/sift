// SPDX-License-Identifier: AGPL-3.0-or-later
/* When a page is read again: for another question or another start, and never for a new size of a
 * page that holds nothing. */
import { beforeEach, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { Grid } from './grid.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

const get = vi.mocked(api.get);
const FIRST = { at: 0 };

function measured(): Grid {
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 600;
	return grid;
}

/** A library of this many files, all alike. */
function holding(length: number): void {
	get.mockImplementation((async (_path: string, options?: { query?: Record<string, unknown> }) => {
		const { limit = 0, offset = 0 } = options?.query ?? {};
		const count = Math.max(0, Math.min(Number(limit), length - Number(offset)));
		const items = Array.from({ length: count }, (_, at) => ({
			id: `f${Number(offset) + at}`,
			width: 1920,
			height: 1080
		}));
		return { items, total: length, offset, limit, problems: [] };
	}) as never);
}

beforeEach(() => vi.clearAllMocks());

it('reads nothing for a new size of a page that holds nothing', async () => {
	holding(0);
	const grid = measured();
	await grid.ask('tags', {}, FIRST);
	grid.screenHeight = 1400;
	expect(grid.ask('tags', {}, FIRST)).toBeNull();
	expect(get).toHaveBeenCalledTimes(1);
});

it('reads again after nothing for another question, and for another start', async () => {
	holding(0);
	const grid = measured();
	await grid.ask('tags', {}, FIRST);
	await grid.ask('people', {}, FIRST);
	expect(get).toHaveBeenCalledTimes(2);
	await grid.ask('people', {}, { at: 40 });
	expect(get.mock.calls.length).toBeGreaterThan(2);
});

it('fills a page of files that grew', async () => {
	holding(4000);
	const grid = measured();
	await grid.ask('tags', {}, FIRST);
	const held = grid.items.length;
	grid.containerWidth = 6000;
	await grid.ask('tags', {}, FIRST);
	expect(grid.items.length).toBeGreaterThan(held);
});
