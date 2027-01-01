import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	allPinned,
	pinAll,
	setFilePinned,
	setFilesPinned,
	type Pinnable
} from '$lib/library/pinning.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

const mocked = vi.mocked(api);

beforeEach(() => {
	vi.clearAllMocks();
	toasts.clear();
});

describe('the address a pin is written to', () => {
	const KINDS: Pinnable[] = ['people', 'sites', 'collections', 'tags', 'photo-sets'];

	it.each(KINDS)('is the wall-s own word for %s', async (kind) => {
		mocked.put.mockResolvedValue({ pinned: true });

		await pinAll(kind, ['x1'], true, () => {});

		expect(mocked.put).toHaveBeenCalledWith(`/${kind}/x1/pin`, { body: { pinned: true } });
	});

	it('a file has an address of its own, and answers the whole opinion', async () => {
		mocked.put.mockResolvedValue({
			asset_id: 'a1',
			favorite: true,
			rating: 4,
			views: 2,
			pinned: true
		});

		const held = await setFilePinned('a1', true);

		expect(mocked.put).toHaveBeenCalledWith('/assets/a1/pin', { body: { pinned: true } });
		expect(held).toEqual({ asset_id: 'a1', favorite: true, rating: 4, views: 2, pinned: true });
	});
});

describe('a whole selection', () => {
	it('moves immediately and settles onto what the server ended up holding', async () => {
		const settled: [string, boolean][] = [];
		mocked.put.mockResolvedValue({ pinned: true });

		expect(await pinAll('tags', ['t1', 't2'], true, (id, on) => settled.push([id, on]))).toBe(true);

		expect(settled).toEqual([
			['t1', true],
			['t2', true],
			['t1', true],
			['t2', true]
		]);
	});

	it('puts every row back when any one of them fails, and says so once', async () => {
		const settled: [string, boolean][] = [];
		mocked.put.mockResolvedValueOnce({ pinned: true }).mockRejectedValueOnce(new Error('no'));

		expect(await pinAll('people', ['p1', 'p2'], true, (id, on) => settled.push([id, on]))).toBe(
			false
		);

		expect(settled.slice(-2)).toEqual([
			['p1', false],
			['p2', false]
		]);
		expect(toasts.items).toHaveLength(1);
		expect(toasts.items[0].tone).toBe('error');
	});
});

describe('what the verb offers over a set of rows', () => {
	it('says pinned only when every one of them is', () => {
		expect(allPinned([true, true])).toBe(true);
	});

	it('reads a MIXED set as not pinned, so the press pins the lot', () => {
		expect(allPinned([true, false])).toBe(false);
		expect(allPinned([false, true])).toBe(false);
	});

	it('reads a row that has no answer as not pinned', () => {
		expect(allPinned([undefined])).toBe(false);
		expect(allPinned([true, undefined])).toBe(false);
	});

	it('offers nothing over an empty set', () => {
		expect(allPinned([])).toBe(false);
	});
});

describe('a selection of files', () => {
	it('goes in ONE request, not one per file', async () => {
		mocked.post.mockResolvedValue({
			changed: 2,
			skipped: 0,
			reason: null,
			reason_many: null,
			vault_locked: false
		});

		const done = await setFilesPinned(['a1', 'a2'], true);

		expect(mocked.post.mock.calls).toEqual([
			['/assets/pin', { body: { asset_ids: ['a1', 'a2'], pinned: true } }]
		]);
		expect(done.changed).toBe(2);
		expect(mocked.put).not.toHaveBeenCalled();
	});
});
