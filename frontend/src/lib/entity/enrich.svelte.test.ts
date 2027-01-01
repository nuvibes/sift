import { beforeEach, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import {
	forgetLink,
	link,
	linksOf,
	madeByGlyph,
	madeBySaid,
	makerOf,
	problemFrom,
	chooserPicture,
	refresh,
	search,
	siteIconAddress
} from '$lib/entity/enrich.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		status: number;
		detail?: string;
		constructor(status: number, message: string, detail?: string) {
			super(message);
			this.status = status;
			this.detail = detail;
		}
	}
}));

const mocked = vi.mocked(api);

beforeEach(() => {
	vi.resetAllMocks();
});

it('reads what has already been agreed, for each kind of subject', async () => {
	mocked.get.mockResolvedValue({ links: [{ box_id: 'box-1' }] });

	await linksOf('person', 'p-1');
	await linksOf('site', 's-1');
	await linksOf('tag', 't-1');

	expect(mocked.get.mock.calls.map((one) => one[0])).toEqual([
		'/stash-boxes/links/person/p-1',
		'/stash-boxes/links/site/s-1',
		'/stash-boxes/links/tag/t-1'
	]);
});

it('answers with nothing rather than throwing when that cannot be read', async () => {
	mocked.get.mockRejectedValue(new ApiError(403, 'forbidden'));

	expect(await linksOf('person', 'p-1')).toEqual([]);
});

it('hands the typed name over as a parameter rather than building the address', async () => {
	mocked.get.mockResolvedValue({ answers: [] });

	await search('person', 'Salt & Pepper');

	expect(mocked.get).toHaveBeenCalledWith('/stash-boxes/search/person', {
		query: { term: 'Salt & Pepper' }
	});
});

it('says which row the chooser was opened on, so a record kept local can be refused', async () => {
	mocked.get.mockResolvedValue({ answers: [] });

	await search('person', 'Salt & Pepper', 'p-1');

	expect(mocked.get).toHaveBeenCalledWith('/stash-boxes/search/person', {
		query: { term: 'Salt & Pepper', about: 'p-1' }
	});
});

it('leaves the row out when the chooser was opened on nothing', async () => {
	mocked.get.mockResolvedValue({ answers: [] });

	await search('person', 'Salt & Pepper');

	expect(mocked.get).toHaveBeenCalledWith('/stash-boxes/search/person', {
		query: { term: 'Salt & Pepper' }
	});
});

it('agrees a link with a PUT, so saying it twice says the same thing', async () => {
	mocked.put.mockResolvedValue({ box_id: 'box-1' });

	await link('person', 'p-1', 'box-1', 'remote-9');

	expect(mocked.put).toHaveBeenCalledWith('/stash-boxes/links/person/p-1/box-1', {
		body: { remote_id: 'remote-9' }
	});
});

it('asks again by hand, and nothing here runs on a timer', async () => {
	mocked.post.mockResolvedValue({ box_id: 'box-1' });

	await refresh('tag', 't-1', 'box-2');

	expect(mocked.post).toHaveBeenCalledWith('/stash-boxes/links/tag/t-1/box-2/refresh', {});
});

it('forgets a link without touching the subject', async () => {
	mocked.del.mockResolvedValue(undefined);

	await forgetLink('site', 's-1', 'box-1');

	expect(mocked.del).toHaveBeenCalledWith('/stash-boxes/links/site/s-1/box-1');
	expect(mocked.put).not.toHaveBeenCalled();
	expect(mocked.post).not.toHaveBeenCalled();
});

it('shows what the server said, and one flat sentence for everything else', () => {
	expect(problemFrom(new ApiError(409, 'no', 'That box is switched off.'))).toBe(
		'That box is switched off.'
	);
	expect(problemFrom(new ApiError(500, 'no'))).toBe(
		"Sift couldn't connect to the stash-box. Try again."
	);
	expect(problemFrom(null)).toBe("Sift couldn't connect to the stash-box. Try again.");
});

it('asks each kind of row who made it at the address that can answer', async () => {
	mocked.get.mockImplementation(async (path: string) =>
		path.startsWith('/stash-boxes/')
			? { links: [], made_by: { kind: 'sift', via: 'folder' } }
			: { kind: 'you', via: null }
	);

	expect(await makerOf('person', 'p-1')).toEqual({ kind: 'sift', via: 'folder' });
	expect(await makerOf('collection', 'c-1')).toEqual({ kind: 'you', via: null });
	expect(await makerOf('photo_set', 'ps-1')).toEqual({ kind: 'you', via: null });

	expect(mocked.get.mock.calls.map((one) => one[0])).toEqual([
		'/stash-boxes/links/person/p-1',
		'/collections/c-1/made-by',
		'/photo-sets/ps-1/made-by'
	]);
});

it('draws no maker line rather than breaking the page when that cannot be read', async () => {
	mocked.get.mockRejectedValue(new ApiError(500, 'no'));

	expect(await makerOf('collection', 'c-1')).toBeNull();
	expect(await makerOf('photo_set', 'ps-1')).toBeNull();
	expect(await makerOf('tag', 't-1')).toBeNull();
});

it('says the maker in the words the header draws, for every kind of maker', () => {
	const made = (kind: string, via: string | null = null, box_name: string | null = null) => ({
		kind,
		via,
		act: null,
		box_id: null,
		box_name,
		box_slug: null,
		user_name: null as string | null
	});

	expect(madeBySaid(made('you'))).toBe('Created by you');
	expect(madeBySaid(made('another_user'))).toBe('Created by another user');
	expect(madeBySaid({ ...made('another_user'), user_name: 'wren' })).toBe('Created by wren');
	expect(madeBySaid(made('somebody'))).toBe('Created before Sift recorded this');
	expect(madeBySaid(made('sift'))).toBe('Created by Sift');
	expect(madeBySaid(made('sift', 'folder'))).toBe('Created by Sift, from a folder name');
	expect(madeBySaid(made('stash_box', null, 'FansDB'))).toBe('Created by FansDB');
	expect(madeBySaid(made('sift', 'stash'))).toBe('Created by a stash-box');
	expect(madeBySaid(made('sift', 'stash_library'))).toBe('Created by Sift, from a Stash library');
});

it('says and draws the act that made a file Sift produced, and the general line where none is stored', () => {
	const produced = (act: string | null) => ({
		kind: 'sift',
		via: 'produced',
		act,
		box_id: null,
		box_name: null,
		box_slug: null,
		user_name: null
	});

	expect(madeBySaid(produced('compress'))).toBe('Created by Sift, while compressing files');
	expect(madeByGlyph(produced('compress'))).toBe('compress');
	expect(madeBySaid(produced('edit'))).toBe('Created by Sift, while editing files');
	expect(madeByGlyph(produced('edit'))).toBe('design_services');
	for (const act of [null, 'later']) {
		expect(madeBySaid(produced(act))).toBe('Created by Sift, while creating a copy');
		expect(madeByGlyph(produced(act))).toBe('auto_fix_high');
	}
	expect(madeBySaid({ ...produced('compress'), via: 'folder' })).toBe(
		'Created by Sift, from a folder name'
	);
	expect(madeByGlyph({ ...produced('compress'), via: 'folder' })).toBe('folder_supervised');
});

it('draws a found site from the pack Sift ships, not from the stash-box', async () => {
	expect(
		chooserPicture({ icon_slug: 'quillhouse', image_url: '/api/stash-boxes/b-1/picture?url=x' })
	).toEqual({
		src: siteIconAddress('quillhouse'),
		instead: '/api/stash-boxes/b-1/picture?url=x'
	});
});

it('keeps the box picture as the second address, so a missing logo changes nothing', async () => {
	expect(chooserPicture({ icon_slug: 'quillhouse', image_url: null })).toEqual({
		src: '/api/sites/icons/quillhouse',
		instead: null
	});
});

it('leaves an entry the pack has never heard of exactly as it was', async () => {
	expect(chooserPicture({ image_url: '/api/stash-boxes/b-1/picture?url=x' })).toEqual({
		src: '/api/stash-boxes/b-1/picture?url=x',
		instead: null
	});
});
