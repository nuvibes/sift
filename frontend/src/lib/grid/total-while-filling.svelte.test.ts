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
	return { id, width: 608, height: 1080 };
}

function held<T>(): { promise: Promise<T>; settle: (value: T) => void } {
	let settle!: (value: T) => void;
	const promise = new Promise<T>((resolve) => (settle = resolve));
	return { promise, settle };
}

function block(limit: number, from: number, total: number) {
	return {
		items: Array.from({ length: limit }, (_, at) => file(`a${from + at}`)),
		total,
		offset: from,
		limit
	};
}

beforeEach(() => vi.clearAllMocks());

describe('a fill whose second request is slow', () => {
	it('publishes the new question total on the first answer, not at the end', async () => {
		const later = held<unknown>();
		let round = 0;
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number } }
		) => {
			const limit = Number(options?.query?.limit ?? 0);
			round += 1;
			if (round === 1) return block(limit, 0, 42);
			return later.promise;
		}) as never);

		const grid = measured();
		grid.total = 97825;

		const filling = grid.loadAt({ q: 'a rarer phrase' }, { at: 0 });
		await vi.waitFor(() => expect(mocked.get.mock.calls.length).toBeGreaterThan(1));

		expect(grid.total).toBe(42);

		later.settle(block(96, 0, 42));
		await filling;
		expect(grid.total).toBe(42);
	});

	it('and a later answer of the same fill may correct it', async () => {
		let round = 0;
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number } }
		) => {
			const limit = Number(options?.query?.limit ?? 0);
			round += 1;
			return block(limit, round === 1 ? 0 : 900, round === 1 ? 200 : 500);
		}) as never);

		const grid = measured();
		await grid.loadAt({ q: 'blue bikini', meaning: '1' }, { at: 0 });

		expect(mocked.get.mock.calls.length).toBeGreaterThan(1);
		expect(grid.total).toBe(500);
	});

	it('and a fill the next question has overtaken publishes nothing', async () => {
		const first = held<unknown>();
		let round = 0;
		mocked.get.mockImplementation((async (
			_path: string,
			options?: { query?: { limit?: number } }
		) => {
			const limit = Number(options?.query?.limit ?? 0);
			round += 1;
			if (round === 1) return first.promise;
			return block(limit, 0, 7);
		}) as never);

		const grid = measured();
		grid.total = 97825;

		const abandoned = grid.loadAt({ q: 'the first phrase' }, { at: 0 });
		await vi.waitFor(() => expect(mocked.get.mock.calls.length).toBe(1));
		const wanted = grid.loadAt({ q: 'the second phrase' }, { at: 0 });
		await wanted;
		expect(grid.total).toBe(7);

		first.settle(block(96, 0, 97825));
		await abandoned;
		expect(grid.total).toBe(7);
	});
});
