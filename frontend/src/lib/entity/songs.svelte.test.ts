// SPDX-License-Identifier: AGPL-3.0-or-later
/* The song store: what a picker is offered, and the writes that put files on a song. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { songs, type Song } from '$lib/entity/songs.svelte';
import { recorded } from '$lib/library/changes.svelte';

const song = (id: string, locked = false): Song => ({ id, name: `Song ${id}`, locked }) as Song;

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

beforeEach(() => {
	vi.spyOn(api, 'get');
	vi.spyOn(api, 'post').mockResolvedValue(WROTE as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

it('offers a picker the songs it can name, and counts only those', async () => {
	vi.mocked(api.get).mockResolvedValue({
		items: [song('1'), song('2', true), song('3')],
		total: 12
	} as never);

	const page = await songs.choices('har', 3);

	expect(page.items.map((one) => one.id)).toEqual(['1', '3']);
	expect(page.total).toBe(11);
	expect(api.get).toHaveBeenCalledWith('/songs', {
		query: { prefix: 'har', anywhere: 'true', limit: 3, offset: 0, sort: 'name_az' }
	});
});

it('reads each of several from its own address', async () => {
	vi.mocked(api.get).mockImplementation((async (path: string) =>
		song(path.split('/').at(-1)!)) as never);

	expect((await songs.several(['1', 'a/b'])).map((one) => one.id)).toEqual(['1', 'a%2Fb']);
});

it('creates a song by its name', async () => {
	vi.mocked(api.post).mockResolvedValue(song('9') as never);
	expect((await songs.create('Harbor lights')).id).toBe('9');
	expect(api.post).toHaveBeenCalledWith('/songs', { body: { name: 'Harbor lights' } });
});

it('puts a large selection on a song in several writes, and tells History once', async () => {
	const history = vi.spyOn(recorded, 'changed');
	const ids = Array.from({ length: 501 }, (_, at) => `f${at}`);

	const done = await songs.add('s1', ids);

	expect(done.changed).toBe(2);
	const sent = vi
		.mocked(api.post)
		.mock.calls.map((call) => call[1] as { body: { asset_ids: string[] } });
	expect(sent.map((one) => one.body.asset_ids.length)).toEqual([500, 1]);
	expect(sent.every((one) => !('query' in one))).toBe(true);
	expect(history).toHaveBeenCalledTimes(1);
});

it('takes files off a song through the same address, told to remove', async () => {
	const history = vi.spyOn(recorded, 'changed');
	await songs.remove('s1', ['f1']);
	expect(api.post).toHaveBeenCalledWith('/songs/s1/files', {
		query: { remove: true },
		body: { asset_ids: ['f1'] }
	});
	expect(history).toHaveBeenCalledTimes(1);
});
