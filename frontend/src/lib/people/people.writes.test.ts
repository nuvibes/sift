/* The People and Sites stores' writes: what each sends, and what the list on screen does after. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	People,
	PeopleSearch,
	peopleNamed,
	Sites,
	type Person,
	type Site
} from '$lib/people/people.svelte';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

const mocked = vi.mocked(api);

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

function person(over: Partial<Person> = {}): Person {
	return {
		id: 'p1',
		name: 'Ada Byron',
		asset_count: 3,
		vault: false,
		locked: false,
		...over
	} as Person;
}

function site(over: Partial<Site> = {}): Site {
	return {
		id: 's1',
		name: 'Another Studio',
		asset_count: 4,
		people_count: 2,
		locked: false,
		...over
	} as Site;
}

const page = <T>(items: T[], total = items.length, offset = 0) => ({
	items,
	total,
	offset,
	limit: 60
});

beforeEach(() => {
	vi.resetAllMocks();
});

describe('a box somebody types a name into', () => {
	it('asks the server for names containing the words, and nothing for an empty box', async () => {
		mocked.get.mockResolvedValue(page([person()]));

		expect(await peopleNamed('  ')).toEqual([]);
		expect(mocked.get).not.toHaveBeenCalled();

		expect(await peopleNamed(' ada ', 5)).toEqual([person()]);
		expect(mocked.get).toHaveBeenCalledWith('/people', {
			query: { prefix: 'ada', anywhere: 'true', limit: '5', offset: '0' }
		});
	});
});

describe("a person's own records", () => {
	it('sends each one to its own address', async () => {
		const store = new People();
		mocked.get.mockResolvedValue([]);
		mocked.post.mockResolvedValue({});

		await store.resolve('ada');
		await store.aliases('p1');
		await store.addAlias('p1', 'A. Byron');
		await store.links('p1');
		await store.addLink('p1', 'https://example.test/ada');
		await store.removeLink('p1', 'l1');
		await store.removeAlias('p1', 'a1');

		expect(mocked.get.mock.calls).toEqual([
			['/people/resolve', { query: { term: 'ada' } }],
			['/people/p1/aliases'],
			['/people/p1/links']
		]);
		expect(mocked.post.mock.calls).toEqual([
			['/people/p1/aliases', { body: { alias: 'A. Byron' } }],
			['/people/p1/links', { body: { url: 'https://example.test/ada' } }]
		]);
		expect(mocked.del.mock.calls).toEqual([['/people/p1/links/l1'], ['/people/p1/aliases/a1']]);
	});

	it('reads several people, one request each', async () => {
		mocked.get.mockImplementation(async (path: string) => person({ id: path.split('/').at(-1) }));
		const store = new People();

		const got = await store.several(['p1', 'p2']);

		expect(got.map((one) => one.id)).toEqual(['p1', 'p2']);
	});
});

describe('putting files on people and Sites', () => {
	it('attaches in one write and reads the list again', async () => {
		mocked.post.mockResolvedValue({ ...WROTE, decision_ids: ['d1'], faces: 1 });
		mocked.get.mockResolvedValue(page([person()]));
		const history = vi.spyOn(recorded, 'changed');
		const store = new People();

		expect(await store.assign(['f1', 'f2'], ['p1'], false)).toEqual({
			...WROTE,
			decision_ids: ['d1'],
			faces: 1
		});

		expect(mocked.post).toHaveBeenCalledWith('/assets/people', {
			body: { asset_ids: ['f1', 'f2'], person_ids: ['p1'], add: false }
		});
		expect(history).toHaveBeenCalled();
		expect(store.items).toEqual([person()]);
	});

	it('keeps the receipt of every request a long selection takes', async () => {
		mocked.post
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d1'], faces: 2 })
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d2'], faces: 1 });
		mocked.get.mockResolvedValue(page([]));
		const files = Array.from({ length: 501 }, (_, at) => `f${at}`);

		const done = await new People().assign(files, ['p1'], false);

		expect(done).toMatchObject({ decision_ids: ['d1', 'd2'], faces: 3 });
	});

	it('sends a typed name once, then who it is and the line the rest joins', async () => {
		const ada = { id: 'p9', name: 'Ada Lovelace', made: true };
		mocked.post
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d1'], faces: 0, person: ada })
			.mockResolvedValueOnce({ ...WROTE, decision_ids: ['d1'], faces: 0, person: null });
		mocked.get.mockResolvedValue(page([]));
		const files = Array.from({ length: 501 }, (_, at) => `f${at}`);

		const done = await new People().assign(files, [], true, 'ada lovelace');

		expect(mocked.post.mock.calls.map(([, sent]) => sent?.body)).toEqual([
			{ asset_ids: files.slice(0, 500), person_ids: [], add: true, new_name: 'ada lovelace' },
			{ asset_ids: ['f500'], person_ids: ['p9'], add: true, decision_ids: ['d1'] }
		]);
		expect(done).toMatchObject({ decision_ids: ['d1'], person: ada });
	});

	it('files under a Site without reading the people again', async () => {
		mocked.post.mockResolvedValue(WROTE);
		const store = new People();

		await store.filedUnder(['f1'], ['s1']);

		expect(mocked.post).toHaveBeenCalledWith('/assets/sites', {
			body: { asset_ids: ['f1'], site_ids: ['s1'], add: true }
		});
		expect(mocked.get).not.toHaveBeenCalled();
	});
});

describe('the people a picker offers', () => {
	it('leaves out a locked row and counts it out of the total', async () => {
		mocked.get.mockResolvedValue(page([person(), person({ id: 'p2', name: '', locked: true })], 9));
		const store = new People();

		const offered = await store.choices('a', 20);

		expect(offered.items.map((one) => one.id)).toEqual(['p1']);
		expect(offered.total).toBe(8);
		expect(mocked.get).toHaveBeenCalledWith('/people', {
			query: { prefix: 'a', anywhere: 'true', limit: 20, offset: 0, sort: 'name_az' }
		});
	});

	it('filters the loaded list by the start of a name', async () => {
		mocked.get.mockResolvedValue(
			page([person(), person({ id: 'p2', name: 'Ada Lovelace' }), person({ id: 'p3', name: 'Bo' })])
		);
		const store = new People();
		await store.load();

		expect(store.matching('ada').map((one) => one.id)).toEqual(['p1', 'p2']);
		expect(store.matching('  ').length).toBe(3);
		expect(store.byId('p3')?.name).toBe('Bo');
	});

	it('asks the server for a name anywhere, inside the wall filters', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();

		await store.matchingAnywhere('by', { tag: ['t1'] }, 50);

		expect(mocked.get).toHaveBeenCalledWith('/people', {
			query: { tag: ['t1'], prefix: 'by', anywhere: 'true', limit: '50' }
		});
	});
});

describe('a person put in the vault, and the heart', () => {
	it('tells the library a person went into the vault', async () => {
		mocked.put.mockResolvedValue(undefined);
		const changed = vi.spyOn(libraryChanges, 'changed');
		const store = new People();

		await store.setVault('p1', true);

		expect(mocked.put).toHaveBeenCalledWith('/people/p1/vault', { body: { vault: true } });
		expect(changed).toHaveBeenCalled();
	});

	it('puts the heart back when its write fails', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockRejectedValue(new Error('down'));

		await expect(store.setFavorite('p1', true)).rejects.toThrow('down');

		expect(store.items[0].favorite).toBeUndefined();
	});

	it('shows the stars the server kept', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue({ rating: 5 });

		await store.setRating('p1', 9);

		expect(store.items[0].rating).toBe(5);
	});

	it('re-reads the list after an edit that puts somebody in the vault', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(person({ vault: true, asset_count: 0 }));

		const saved = await store.update('p1', 'Ada Byron', true);

		expect(saved.asset_count).toBe(3);
		expect(mocked.get).toHaveBeenCalledTimes(2);
	});
});

describe("a person's cover", () => {
	it('keeps the count the list holds over the reply', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(person({ asset_count: 0, cover_asset_id: 'f9' }));

		const took = await store.setCover('p1', 'f9');

		expect(took.asset_count).toBe(3);
		expect(store.items[0].cover_asset_id).toBe('f9');
	});

	it('uploads a picture from the disk as a form', async () => {
		mocked.post.mockResolvedValue(person({ cover_upload_id: 'u1' }));
		const store = new People();

		await store.uploadCover('p1', new File(['x'], 'cover.png'));

		const [path, options] = mocked.post.mock.calls[0];
		expect(path).toBe('/people/p1/cover-picture');
		expect((options as { body: FormData }).body.get('file')).toBeInstanceOf(File);
	});
});

describe('removing a person', () => {
	it('takes the row off the page and one off the count', async () => {
		mocked.get.mockResolvedValue(page([person(), person({ id: 'p2' })], 10));
		const store = new People();
		await store.load();
		mocked.del.mockResolvedValue(undefined);

		await store.remove('p1');
		await store.remove('not-on-this-page');

		expect(store.items.map((one) => one.id)).toEqual(['p2']);
		expect(store.total).toBe(9);
	});
});

describe('the People wall search', () => {
	it('answers the words typed, clears on an empty box, and asks again on the bell', async () => {
		const ask = vi.fn(async (term: string) => [person({ name: term })]);
		const search = new PeopleSearch(ask);

		expect(await search.run(' ada ')).toBe(true);
		expect(search.matches?.[0].name).toBe('ada');
		expect(search.searched).toBe('ada');

		await search.again();
		expect(ask).toHaveBeenCalledTimes(2);

		expect(await search.run('')).toBe(true);
		expect(search.matches).toBeNull();
		await search.again();
		expect(ask).toHaveBeenCalledTimes(2);
	});

	it('drops an answer overtaken by a later search', async () => {
		let release: (found: Person[]) => void = () => {};
		const ask = vi
			.fn<(term: string) => Promise<Person[]>>()
			.mockImplementationOnce(() => new Promise((done) => (release = done)))
			.mockResolvedValueOnce([person({ id: 'later' })]);
		const search = new PeopleSearch(ask);

		const first = search.run('ad');
		expect(await search.run('ada')).toBe(true);
		release([person({ id: 'earlier' })]);

		expect(await first).toBe(false);
		expect(search.matches?.[0].id).toBe('later');
		expect(search.searching).toBe(false);
	});

	it('hands a failed search back, and keeps the answer on a failed bell', async () => {
		const ask = vi
			.fn<(term: string) => Promise<Person[]>>()
			.mockResolvedValueOnce([person()])
			.mockRejectedValue(new Error('down'));
		const search = new PeopleSearch(ask);
		await search.run('ada');

		await search.again();
		expect(search.matches).toEqual([person()]);

		await expect(search.run('bo')).rejects.toThrow('down');
	});
});

describe('the Sites store', () => {
	it('reads a page from a row the address names, and says when it could not', async () => {
		mocked.get.mockResolvedValueOnce(page([site()], 30, 12));
		const store = new Sites();

		await store.load('name_az', 0, 10, {}, 'an', 's1');

		expect(mocked.get).toHaveBeenCalledWith('/sites', {
			query: { sort: 'name_az', limit: 10, prefix: 'an', from: 's1' }
		});
		expect(store.at).toBe(12);
		expect(store.total).toBe(30);

		mocked.get.mockRejectedValueOnce(new Error('down'));
		await store.load();
		expect(store.failed).toBe(true);
		expect(store.loading).toBe(false);
	});

	it('forgets what it held', async () => {
		mocked.get.mockResolvedValueOnce(page([site()]));
		const store = new Sites();
		await store.load();

		store.forget();

		expect(store.items).toEqual([]);
		expect(store.loaded).toBe(false);
	});

	it('offers a picker the Sites whose names can be seen', async () => {
		mocked.get.mockResolvedValueOnce(page([site(), site({ id: 's2', locked: true })], 5));
		const store = new Sites();

		const offered = await store.choices('an');

		expect(offered.items.map((one) => one.id)).toEqual(['s1']);
		expect(offered.total).toBe(4);
	});

	it('counts a new Site once, and an existing one not at all', async () => {
		const store = new Sites();
		mocked.post.mockResolvedValueOnce(site({ id: 's2', name: 'Bay' }));
		mocked.post.mockResolvedValueOnce(site({ id: 's2', name: 'Bay' }));

		await store.create('Bay', { notes: null, aliases: [], parent: null, links: [] });
		await store.create('bay');

		expect(store.items.map((one) => one.id)).toEqual(['s2']);
		expect(store.total).toBe(1);
		expect(mocked.post.mock.calls[0]).toEqual([
			'/sites',
			{ body: { name: 'Bay', notes: null, aliases: [], parent: null, links: [] } }
		]);
	});

	it('keeps the counts it holds over a rename reply', async () => {
		mocked.get.mockResolvedValueOnce(page([site()]));
		const store = new Sites();
		await store.load();
		mocked.put.mockResolvedValueOnce(site({ name: 'Bay', asset_count: 0, people_count: 0 }));

		const saved = await store.save('s1', 'Bay');

		expect(saved).toMatchObject({ name: 'Bay', asset_count: 4, people_count: 2 });
	});

	it('writes the heart and the stars, and puts them back on a failure', async () => {
		mocked.get.mockResolvedValueOnce(page([site()]));
		const store = new Sites();
		await store.load();
		mocked.put.mockResolvedValueOnce({ favorite: true });
		await store.setFavorite('s1', true);
		expect(store.items[0].favorite).toBe(true);

		mocked.put.mockRejectedValueOnce(new Error('down'));
		await expect(store.setRating('s1', 4)).rejects.toThrow('down');
		expect(store.items[0].rating).toBeUndefined();
	});

	it('leaves the record half out of a details write that has none', async () => {
		mocked.get.mockResolvedValueOnce(page([site()]));
		const store = new Sites();
		await store.load();
		mocked.put.mockResolvedValue(undefined);

		await store.setDetails('s1', 'Notes');
		await store.setDetails('s1', null, { aliases: ['B'], parent: 's0', links: ['https://x.test'] });

		expect(mocked.put.mock.calls).toEqual([
			['/sites/s1/details', { body: { notes: 'Notes' } }],
			[
				'/sites/s1/details',
				{ body: { notes: null, aliases: ['B'], parent: 's0', links: ['https://x.test'] } }
			]
		]);
		expect(store.items[0].notes).toBeNull();
	});

	it('takes a cover from a file or from the disk', async () => {
		mocked.get.mockResolvedValueOnce(page([site()]));
		const store = new Sites();
		await store.load();
		mocked.put.mockResolvedValueOnce(site({ cover_asset_id: 'f1' }));
		mocked.post.mockResolvedValueOnce(site({ cover_upload_id: 'u1' }));

		await store.setCover('s1', 'f1');
		expect(store.items[0].cover_asset_id).toBe('f1');
		await store.uploadCover('s1', new File(['x'], 'cover.png'));
		expect(store.items[0].cover_upload_id).toBe('u1');
	});

	it('removes a Site, goes into the vault and reads by id', async () => {
		mocked.get.mockResolvedValueOnce(page([site(), site({ id: 's2' })], 2));
		const store = new Sites();
		await store.load();
		mocked.del.mockResolvedValue(undefined);

		await store.remove('s1');
		expect(store.items.map((one) => one.id)).toEqual(['s2']);
		expect(store.total).toBe(1);
		expect(store.byId('s2')).toBeDefined();

		mocked.put.mockResolvedValueOnce(undefined);
		mocked.get.mockResolvedValueOnce(page([]));
		await store.setVault('s2', true);
		expect(mocked.put).toHaveBeenCalledWith('/sites/s2/vault', { body: { vault: true } });
		expect(store.items).toEqual([]);

		mocked.get.mockImplementation(async (path: string) => site({ id: path.split('/').at(-1) }));
		expect((await store.several(['a', 'b'])).map((one) => one.id)).toEqual(['a', 'b']);
	});
});
