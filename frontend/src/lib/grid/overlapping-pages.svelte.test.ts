import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Grid } from './grid.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

const mocked = vi.mocked(api);

function measured(): Grid {
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	return grid;
}

function file(id: string) {
	return { id, width: 300, height: 1080 };
}

beforeEach(() => vi.clearAllMocks());

describe('a page topped up from a set that moved under it', () => {
	it('holds each file once, however much the blocks overlap', async () => {
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number } }
		) => ({
			items: Array.from({ length: Number(options?.query?.limit ?? 0) }, (_, at) => file(`a${at}`)),
			total: 500,
			offset: 0,
			limit: Number(options?.query?.limit ?? 0)
		})) as never);

		const grid = measured();
		await grid.loadAt({ q: 'blue sky', meaning: '1' }, { at: 0 });

		const ids = grid.items.map((item) => item.id);
		expect(new Set(ids).size).toBe(ids.length);
	});

	it('still takes what is new in the block that overlapped', async () => {
		let round = 0;
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number } }
		) => {
			const limit = Number(options?.query?.limit ?? 0);
			const from = round === 0 ? 0 : limit - 10;
			round += 1;
			return {
				items: Array.from({ length: limit }, (_, at) => file(`a${from + at}`)),
				total: 500,
				offset: 0,
				limit
			};
		}) as never);

		const grid = measured();
		await grid.loadAt({ q: 'blue sky', meaning: '1' }, { at: 0 });

		const ids = grid.items.map((item) => item.id);
		expect(mocked.get.mock.calls.length).toBeGreaterThan(1);
		expect(new Set(ids).size).toBe(ids.length);
		expect(ids.length).toBeGreaterThan(
			Number((mocked.get.mock.calls[0][1]?.query as { limit?: number } | undefined)?.limit ?? 0)
		);
	});

	it('and the ordinary case is untouched: a list pages exactly as it did', async () => {
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number; offset?: number } }
		) => {
			const limit = Number(options?.query?.limit ?? 0);
			const offset = Number(options?.query?.offset ?? 0);
			return {
				items: Array.from({ length: limit }, (_, at) => file(`a${offset + at}`)),
				total: 5000,
				offset,
				limit
			};
		}) as never);

		const grid = measured();
		await grid.loadAt({ sort: 'newest' }, { at: 0 });

		const ids = grid.items.map((item) => item.id);
		expect(ids[0]).toBe('a0');
		expect(new Set(ids).size).toBe(ids.length);
	});
});
