// SPDX-License-Identifier: AGPL-3.0-or-later
/* The tag picker a wall of people, Sites, Collections or Photo Sets offers. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));

import { tagPickerFor } from './entity-tags.svelte';

beforeEach(() => {
	mocks.get.mockReset();
	mocks.post.mockReset();
});

it('offers the tags the typed letters match, and how many more there are', async () => {
	mocks.get.mockResolvedValue({
		items: [
			{ id: 't1', name: 'beach' },
			{ id: 't2', name: 'bench' }
		],
		total: 12
	});
	const asked = await tagPickerFor('people', 'people', vi.fn()).ask('be');
	expect(mocks.get).toHaveBeenCalledWith('/tags', {
		query: expect.objectContaining({ prefix: 'be', offset: 0 })
	});
	expect(asked.choices.map(({ id, name }) => ({ id, name }))).toEqual([
		{ id: 't1', name: 'beach' },
		{ id: 't2', name: 'bench' }
	]);
	expect(asked.more).toBe(10);
});

it('makes a tag of a new name, and offers what the server stored', async () => {
	mocks.post.mockResolvedValue({ id: 't9', name: 'harbour', asset_count: 0 });
	const made = await tagPickerFor('sites', 'Sites', vi.fn()).create?.('  harbour');
	expect(mocks.post).toHaveBeenCalledWith('/tags', { body: { name: '  harbour' } });
	expect(made).toEqual({ id: 't9', name: 'harbour' });
});
