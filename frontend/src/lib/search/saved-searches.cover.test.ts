// SPDX-License-Identifier: AGPL-3.0-or-later
/* A saved search changed in place, and the one a wall opens with. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: mocks
}));

import { savedSearches } from './saved-searches.svelte';

const saved = (over: object = {}) => ({
	id: 's1',
	name: 'beach',
	kind: 'asset',
	query: 'tags=beach',
	...over
});

beforeEach(() => {
	vi.resetAllMocks();
	savedSearches.items = [saved()];
	savedSearches.loaded = true;
});

it('is written over under its own name, on its own wall, and read back', async () => {
	mocks.get.mockResolvedValue({ items: [saved({ kind: 'person', query: 'tags=dune' })] });
	await savedSearches.update('beach', 'tags=dune&offset=40', 'person');
	expect(mocks.post).toHaveBeenCalledWith('/search/saved', {
		body: { name: 'beach', kind: 'person', query: 'tags=dune' }
	});
	expect(savedSearches.on('person').map((one) => one.query)).toEqual(['tags=dune']);
});

it('becomes what a wall opens with, and stops being it', async () => {
	mocks.get.mockResolvedValueOnce({ items: [saved({ opens_wall: 'browse' })] });
	await savedSearches.openWith('s1', 'browse');
	expect(savedSearches.opening('browse')?.id).toBe('s1');

	mocks.get.mockResolvedValueOnce({ items: [saved({ opens_wall: null })] });
	await savedSearches.openWith('s1', null);
	expect(savedSearches.opening('browse')).toBeUndefined();
	expect(mocks.put.mock.calls).toEqual([
		['/search/saved/s1/opens-with', { body: { wall: 'browse' } }],
		['/search/saved/s1/opens-with', { body: { wall: null } }]
	]);
});
