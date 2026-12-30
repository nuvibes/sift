// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Tags and Collections stores' writes: what each sends, and what the page then shows. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Tags, type Tag } from '$lib/entity/tags.svelte';
import { recorded } from '$lib/library/changes.svelte';
import { Collections, type Collection } from '$lib/library/collections.svelte';
import { session } from '$lib/shell/session.svelte';

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

const tag = (id: string, over: Partial<Tag> = {}): Tag =>
	({ id, name: id, asset_count: 1, ...over }) as Tag;
const collection = (id: string, over: Partial<Collection> = {}): Collection =>
	({ id, name: id, ...over }) as Collection;

const page = (items: object[], total = items.length) => ({ items, total, offset: 0, limit: 60 });

beforeEach(() => {
	vi.spyOn(api, 'get').mockResolvedValue(page([]) as never);
	for (const verb of ['post', 'put', 'del'] as const) {
		vi.spyOn(api, verb).mockResolvedValue(WROTE as never);
	}
	session.viewer = { role: 'admin' } as never;
});

afterEach(() => {
	session.viewer = undefined;
	vi.restoreAllMocks();
});

describe('a picker', () => {
	it('is offered the tags it can name, and counts only those', async () => {
		vi.mocked(api.get).mockResolvedValue(
			page([tag('beach'), tag('hidden', { locked: true } as never)], 9) as never
		);
		const got = await new Tags().choices('be', 5);
		expect(got.items.map((one) => one.id)).toEqual(['beach']);
		expect(got.total).toBe(8);
		expect(api.get).toHaveBeenCalledWith('/tags', {
			query: { prefix: 'be', limit: 5, offset: 0, sort: 'name_az' }
		});
	});

	it('is offered every collection by an admin, and only their own by anybody else', async () => {
		const store = new Collections();
		await store.choices('su', 5);
		session.viewer = { role: 'guest' } as never;
		await store.choices('su', 5);
		const asked = vi.mocked(api.get).mock.calls.map((call) => call[1]?.query);
		expect(asked[0]).not.toHaveProperty('mine');
		expect(asked[1]).toMatchObject({ prefix: 'su', mine: 'yes' });
	});
});

describe('a tag', () => {
	it('keeps the count the page holds when its record is written, and finds its new place', async () => {
		const store = new Tags();
		store.items = [tag('a', { asset_count: 5 }), tag('b', { asset_count: 5 })];
		vi.mocked(api.put).mockResolvedValue(tag('a', { name: 'pier', asset_count: 0 }) as never);
		const record = { name: 'pier', description: '', category: '', aliases: [], parent: 'sea' };

		const written = await store.update('a', record);

		expect(api.put).toHaveBeenCalledWith('/tags/a', { body: record });
		expect(written.asset_count).toBe(5);
		expect(store.items.map((one) => one.name)).toEqual(['b', 'pier']);
	});

	it('sends a typed name once, then its tag and the line the rest joins', async () => {
		const pier = { id: 't9', name: 'pier', made: true };
		vi.mocked(api.post)
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d1'], tag: pier } as never)
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d1'], tag: null } as never);
		const files = Array.from({ length: 501 }, (_, at) => `f${at}`);

		const done = await new Tags().assign(files, [], true, 'pier');

		expect(vi.mocked(api.post).mock.calls.map(([, sent]) => sent?.body)).toEqual([
			{ asset_ids: files.slice(0, 500), tag_ids: [], add: true, new_name: 'pier' },
			{ asset_ids: ['f500'], tag_ids: ['t9'], add: true, decision_ids: ['d1'] }
		]);
		expect(done).toMatchObject({ decision_ids: ['d1'], tag: pier });
	});

	it('goes on files without moving them, tells History, and reads its counts again', async () => {
		const history = vi.spyOn(recorded, 'changed');
		const store = new Tags();

		expect(await store.assign(['f1'], ['a'], false)).toEqual(WROTE);

		expect(api.post).toHaveBeenCalledWith('/assets/tags', {
			body: { asset_ids: ['f1'], tag_ids: ['a'], add: false }
		});
		expect(history).toHaveBeenCalledTimes(1);
		expect(api.get).toHaveBeenCalledWith('/tags', expect.anything());
	});

	it('takes a picture from the library or from the disk, drawn from the answer', async () => {
		const store = new Tags();
		store.items = [tag('a'), tag('b')];
		vi.mocked(api.put).mockResolvedValue(tag('a', { cover_asset_id: 'f1' } as never) as never);
		await store.setCover('a', 'f1', 1500);
		expect(vi.mocked(api.put).mock.calls[0]).toEqual([
			'/tags/a/cover',
			{ body: expect.objectContaining({ asset_id: 'f1', at_ms: 1500 }) }
		]);
		expect(store.items[0]).toMatchObject({ cover_asset_id: 'f1' });

		vi.mocked(api.post).mockResolvedValue(tag('b', { cover_upload_id: 'u1' } as never) as never);
		const file = new File(['x'], 'cover.png', { type: 'image/png' });
		await store.uploadCover('b', file);
		const [path, sent] = vi.mocked(api.post).mock.calls[0];
		expect(path).toBe('/tags/b/cover-picture');
		expect((sent?.body as FormData).get('file')).toMatchObject({ name: 'cover.png' });
		expect(store.items[1]).toMatchObject({ cover_upload_id: 'u1' });
	});

	it('is found by its beginning, by its id, and from the server by its page', async () => {
		const store = new Tags();
		store.items = [tag('Beach'), tag('Pier')];
		expect(store.matching(' be ').map((one) => one.id)).toEqual(['Beach']);
		expect(store.matching('  ')).toHaveLength(2);
		expect(store.byId('Pier')?.id).toBe('Pier');
		expect(store.byId('gone')).toBeUndefined();
		await store.one('t1');
		expect(api.get).toHaveBeenCalledWith('/tags/t1');
	});
});

describe('a collection', () => {
	it('takes files in and out, telling History and reading the page again each time', async () => {
		const history = vi.spyOn(recorded, 'changed');
		const store = new Collections();

		await store.add('c1', ['f1', 'f2']);
		await store.removeItems('c1', ['f1']);

		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/collections/c1/items', { body: { asset_ids: ['f1', 'f2'], action: 'add' } }],
			['/collections/c1/items', { body: { asset_ids: ['f1'], action: 'remove' } }]
		]);
		expect(history).toHaveBeenCalledTimes(2);
		expect(api.get).toHaveBeenCalledTimes(2);
	});

	it('goes behind the vault, and the page is read again without it', async () => {
		const store = new Collections();
		store.items = [collection('c1')];
		await store.setVault('c1', true);
		expect(api.put).toHaveBeenCalledWith('/collections/c1/vault', { body: { vault: true } });
		expect(store.items).toEqual([]);
	});

	it('takes a picture from the library or from the disk, drawn from the answer', async () => {
		const store = new Collections();
		store.items = [collection('c1'), collection('c2')];
		vi.mocked(api.put).mockResolvedValue(collection('c1', { cover_asset_id: 'f1' }) as never);
		await store.setCover('c1', 'f1');
		expect(store.byId('c1')?.cover_asset_id).toBe('f1');

		vi.mocked(api.post).mockResolvedValue(collection('c2', { cover_upload_id: 'u1' }) as never);
		await store.uploadCover('c2', new File(['x'], 'cover.png'));
		expect(vi.mocked(api.post).mock.calls[0][0]).toBe('/collections/c2/cover-picture');
		expect(store.byId('c2')?.cover_upload_id).toBe('u1');
		await store.one('c1');
		expect(api.get).toHaveBeenCalledWith('/collections/c1');
	});
});
