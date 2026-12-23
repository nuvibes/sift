// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a menu draws where the server will not say how enrichment stands: nothing. */
import { beforeEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

import { enrichmentOf, loadSongLookup, refusedOutside, songLookup } from './enrichment.svelte';

beforeEach(() => {
	get.mockReset().mockRejectedValue(new Error('no'));
});

it('does not call a thing refused when its standing could not be asked', async () => {
	const state = await enrichmentOf('person', 'p1');
	expect(get).toHaveBeenCalledWith('/stash-boxes/enrichment/person/p1');
	expect(state).toBeNull();
	expect(refusedOutside(state)).toEqual({ refused: false, why: undefined });
});

it('offers no song lookup where it could not be asked about, and asks once', async () => {
	loadSongLookup();
	await Promise.allSettled(get.mock.results.map((one) => one.value));
	loadSongLookup();
	expect(get.mock.calls).toEqual([['/music/lookup']]);
	expect(songLookup()).toBeNull();
});
