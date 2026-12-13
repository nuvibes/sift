/* The reader a run keeps past the page: values only, its question copied when it is made. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

const asked = vi.hoisted(() => ({
	calls: [] as { path: string; query: Record<string, unknown> }[]
}));
const failing = vi.hoisted(() => ({ yes: false }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			asked.calls.push({ path, query: { ...(options?.query ?? {}) } });
			if (failing.yes) throw new Error('refused');
			const query = options?.query ?? {};
			if (query.from !== undefined) return { items: [{ id: query.from }], offset: 41 };
			return {
				items: [
					{ id: 'm1', asset_id: 'v1', media_type: 'video' },
					{ id: 'p1', media_type: 'image' }
				],
				offset: query.offset
			};
		})
	},
	ApiError: class extends Error {}
}));

import { wallRun } from './wall-run';
import { ASSET_SOURCE } from '$lib/grid/grid.svelte';

beforeEach(() => {
	asked.calls = [];
	failing.yes = false;
});

describe('a run read past the page', () => {
	it('asks the question the wall asked when the run began, not what it asks later', async () => {
		const question: Record<string, string> = { sort: 'newest', q: 'beach' };
		const reader = wallRun({
			source: ASSET_SOURCE,
			query: question,
			from: 0,
			total: 9,
			shuffles: true
		});
		question.q = 'changed';

		const block = await reader.fetch(60, 60);

		expect(asked.calls[0].query).toMatchObject({ sort: 'newest', q: 'beach', offset: 60 });
		// A moment steps to its video; a still does not run.
		expect(block).toEqual([
			{ id: 'v1', runs: true },
			{ id: 'p1', runs: false }
		]);
	});

	it('reads the shuffled list under the seed, less the pin', async () => {
		const reader = wallRun({
			source: ASSET_SOURCE,
			query: { sort: 'newest', pinned_first: 'true' },
			from: 0,
			total: 9,
			shuffles: true
		});

		await reader.fetch(0, 60, { seed: 7 });

		expect(asked.calls[0].query.seed).toBe('7');
		expect(asked.calls[0].query.pinned_first).toBeUndefined();
		expect(asked.calls[0].query.sort).not.toBe('newest');
	});

	it('finds a file in the list, and answers nothing more when the server refuses', async () => {
		const reader = wallRun({ source: ASSET_SOURCE, query: {}, from: 0, total: 9, shuffles: false });
		expect(await reader.locate?.('x')).toBe(41);

		failing.yes = true;
		expect(await reader.fetch(0, 60)).toEqual([]);
	});
});
