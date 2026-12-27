// SPDX-License-Identifier: AGPL-3.0-or-later
/* The heart, the stars and the O counter: drawn on the press, settled onto the server's answer,
 * and put back when the write is refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { assetState, type AssetOpinion } from '$lib/library/changes.svelte';
import { judge, tally, type Counted, type Subject } from '$lib/library/judgement.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const answer = (over: Partial<AssetOpinion>): AssetOpinion =>
	({ asset_id: 'f1', favorite: false, rating: null, o_count: 0, ...over }) as AssetOpinion;

const settled = async () => {
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
};

let put: ReturnType<typeof vi.spyOn>;
let said: ReturnType<typeof vi.spyOn>;
let stop: (() => void) | null = null;

/** Run what a component would call during its setup. */
function inside<T>(make: () => T): T {
	let made!: T;
	stop = $effect.root(() => {
		made = make();
	});
	flushSync();
	return made;
}

beforeEach(() => {
	put = vi.spyOn(api, 'put');
	said = vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
});

afterEach(() => {
	stop?.();
	stop = null;
	vi.restoreAllMocks();
});

describe('the heart and the stars', () => {
	it('draws the press immediately and sends it to the file it was made on', async () => {
		put.mockResolvedValue(answer({ favorite: true, rating: 3 }));
		const told = vi.spyOn(assetState, 'changed');
		const file: Subject = { id: 'f1', favorite: false, rating: 3 };
		const judged = inside(() => judge(() => file));

		judged.setFavorite(true);

		expect(judged.favorite).toBe(true);
		expect(judged.rating).toBe(3);
		expect(put).toHaveBeenCalledWith('/assets/f1/favorite', { body: { favorite: true } });
		await settled();
		expect(told).toHaveBeenCalledWith(answer({ favorite: true, rating: 3 }));
	});

	it("keeps the server's answer over what was asked for", async () => {
		put.mockResolvedValue(answer({ favorite: true, rating: 4 }));
		const judged = inside(() => judge(() => ({ id: 'f1', favorite: true, rating: null })));

		judged.setRating(5);
		expect(judged.rating).toBe(5);
		await settled();

		expect(put).toHaveBeenCalledWith('/assets/f1/rating', { body: { rating: 5 } });
		expect(judged.rating).toBe(4);
		expect(judged.favorite).toBe(true);
	});

	it('goes back to what it was, and says so, when the write is refused', async () => {
		put.mockRejectedValue(new Error('no'));
		const judged = inside(() => judge(() => ({ id: 'f1', favorite: false, rating: 2 })));

		judged.setRating(null);
		expect(judged.rating).toBeNull();
		await settled();

		expect(judged.rating).toBe(2);
		expect(said).toHaveBeenCalledWith("Sift couldn't save the change", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('offers to unlock when the file is behind a locked vault', async () => {
		put.mockRejectedValue(new ApiError(423, 'locked', "It's in your vault"));
		const judged = inside(() => judge(() => ({ id: 'f1', favorite: false, rating: null })));

		judged.setFavorite(true);
		await settled();

		expect(judged.favorite).toBe(false);
		expect(said.mock.calls[0][1]).toMatchObject({ action: { label: 'Unlock' } });
	});

	it('follows the same file changed elsewhere, and no other file', () => {
		const judged = inside(() => judge(() => ({ id: 'f1', favorite: false, rating: null })));

		assetState.changed(answer({ asset_id: 'f2', favorite: true, rating: 5 }));
		flushSync();
		expect(judged.favorite).toBe(false);

		assetState.changed(answer({ favorite: true, rating: 1 }));
		flushSync();
		expect(judged.favorite).toBe(true);
		expect(judged.rating).toBe(1);
	});

	it("does not carry one file's answer to the next", async () => {
		put.mockResolvedValue(answer({ favorite: true }));
		let file = $state<Subject>({ id: 'f1', favorite: false, rating: null });
		const judged = inside(() => judge(() => file));
		judged.setFavorite(true);
		await settled();

		file = { id: 'f2', favorite: false, rating: 2 };
		flushSync();

		expect(judged.favorite).toBe(false);
		expect(judged.rating).toBe(2);
	});
});

describe('the O counter', () => {
	it('counts up, down and to nothing, and never below it', async () => {
		put.mockImplementation(async () => answer({ o_count: 0 }));
		const counted = inside(() => tally(() => ({ id: 'f1', o_count: 1 })));

		counted.more();
		expect(counted.count).toBe(2);
		await settled();
		expect(counted.count).toBe(0);

		counted.less();
		expect(counted.count).toBe(0);
		await settled();
		counted.clear();
		await settled();

		expect(put.mock.calls.map((call: unknown[]) => call[1])).toEqual([
			{ body: { change: 'up' } },
			{ body: { change: 'down' } },
			{ body: { change: 'reset' } }
		]);
		expect(put.mock.calls[0][0]).toBe('/assets/f1/o-count');
	});

	it('puts the number back when the press is refused', async () => {
		put.mockRejectedValue(new Error('no'));
		const counted = inside(() => tally(() => ({ id: 'f1', o_count: 7 })));

		counted.clear();
		expect(counted.count).toBe(0);
		await settled();

		expect(counted.count).toBe(7);
		expect(said).toHaveBeenCalledTimes(1);
	});

	it('takes a press made elsewhere, and starts again on the next file', () => {
		let file = $state<Counted>({ id: 'f1', o_count: 1 });
		const counted = inside(() => tally(() => file));

		assetState.changed(answer({ asset_id: 'f2', o_count: 30 }));
		flushSync();
		expect(counted.count).toBe(1);
		assetState.changed(answer({ o_count: 9 }));
		flushSync();
		expect(counted.count).toBe(9);

		file = { id: 'f3', o_count: 4 };
		flushSync();
		expect(counted.count).toBe(4);
	});
});
