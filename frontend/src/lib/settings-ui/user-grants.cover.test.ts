/* Where each granted thing opens, and which page of a long list the pager asks for. */

import { afterEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

import { GrantedList, grantedHref, type GrantedThing } from './user-grants.svelte';

function thing(id: string): GrantedThing {
	return {
		id,
		name: `folder ${id}`,
		place: null,
		created_at: 0,
		direct: true,
		files: 1,
		hidden: false,
		hidden_files: 0,
		restricted: false,
		through: [],
		within: null
	};
}

function listOf(total: number): GrantedList {
	return new GrantedList('quillmoss', 'folder', 'share', () => total, ['folder', 'folders']);
}

/** The offset the last request asked for. */
function asked(): number {
	return mocks.get.mock.lastCall?.[1].query.offset;
}

afterEach(() => {
	vi.resetAllMocks();
});

it('opens each kind of thing on its own page', () => {
	const at = { id: 'a1', place: null };
	expect(grantedHref('collection', at)).toBe('/collections/a1');
	expect(grantedHref('site', at)).toBe('/sites/a1');
	expect(grantedHref('photo_set', at)).toBe('/photo-sets/a1');
	expect(grantedHref('song', at)).toBe('/songs/a1');
});

it('gives no link to the whole library, which has no page of its own', () => {
	expect(grantedHref('global', { id: 'a1', place: null })).toBeNull();
});

it('asks for the pages the pager names, never before the first or past the last', async () => {
	mocks.get.mockResolvedValue({ items: [thing('one')] });
	const list = listOf(120);
	await list.read();

	list.pager.onlast?.();
	await vi.waitFor(() => expect(list.at).toBe(100));
	expect(mocks.get).toHaveBeenLastCalledWith('/sharing/granted/things', {
		query: { user: 'quillmoss', kind: 'folder', effect: 'share', offset: 100, limit: 50 }
	});

	list.pager.onprevious?.();
	await vi.waitFor(() => expect(list.at).toBe(50));

	list.pager.onfirst?.();
	await vi.waitFor(() => expect(list.at).toBe(0));

	mocks.get.mockClear();
	list.pager.onprevious?.();
	expect(mocks.get).toHaveBeenCalledOnce();
	expect(asked()).toBe(0);
});

it('jumps to the page that holds the position typed', async () => {
	mocks.get.mockResolvedValue({ items: [] });
	const list = listOf(120);

	list.pager.onjump?.(51);
	await vi.waitFor(() => expect(list.at).toBe(50));

	list.pager.onjump?.(50);
	await vi.waitFor(() => expect(list.at).toBe(0));
});

it('keeps the page it holds when the next one cannot be read, and says it failed', async () => {
	mocks.get.mockResolvedValueOnce({ items: [thing('one')] });
	const list = listOf(120);
	await list.read();

	mocks.get.mockRejectedValueOnce(new Error('offline'));
	await list.read(50);

	expect(list.failed).toBe(true);
	expect(list.at).toBe(0);
	expect(list.things.map((one) => one.id)).toEqual(['one']);

	mocks.get.mockResolvedValueOnce({ items: [thing('two')] });
	await list.read(50);
	expect(list.failed).toBe(false);
	expect(list.at).toBe(50);
});
