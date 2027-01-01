import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { People, Sites, type Person, type Site } from '$lib/people/people.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		status: number;
		constructor(status: number) {
			super('failed');
			this.status = status;
		}
	}
}));

const mocked = vi.mocked(api);

function page(items: Person[], total = items.length) {
	return { items, total, limit: 60, offset: 0 };
}

function person(overrides: Partial<Person> = {}): Person {
	return {
		size_bytes: null,
		counts: {},
		id: 'p1',
		name: 'Jane Doe',
		locked: false,
		vault: false,
		source_name: null,
		notes: null,
		cover_asset_id: null,
		cover_upload_id: null,
		cover_at_ms: null,
		cover_frame: null,
		cover_track_id: null,
		asset_count: 3,
		o_count: 0,
		merging: false,
		favorite: false,
		pinned: false,
		pmv_creator: false,
		rating: null,
		keep_local: false,
		keep_from_swaps: false,
		automatic: false,
		source: null,
		faces_claimed: 0,
		named_faces: 0,
		shared: false,
		restricted: false,
		guests_off: false,
		art: null,
		record: null,
		...overrides
	};
}

beforeEach(() => {
	vi.resetAllMocks();
});

describe('the people list', () => {
	it('holds what the server sent', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();

		await store.load();

		expect(store.items).toEqual([person()]);
		expect(store.loaded).toBe(true);
		expect(store.failed).toBe(false);
	});

	it('says so rather than showing a stale list when the load fails', async () => {
		mocked.get.mockResolvedValueOnce(page([person()]));
		const store = new People();
		await store.load();
		expect(store.items).toHaveLength(1);

		mocked.get.mockRejectedValueOnce(new Error('offline'));
		await store.load();

		expect(store.failed).toBe(true);
	});

	it('lets a newer response win over one that was slower', async () => {
		const store = new People();
		let releaseFirst: (value: ReturnType<typeof page>) => void = () => {};
		mocked.get
			.mockReturnValueOnce(
				new Promise<ReturnType<typeof page>>((resolve) => {
					releaseFirst = resolve;
				})
			)
			.mockResolvedValueOnce(page([person({ id: 'p2', name: 'Second' })]));

		const first = store.load('ja');
		const second = store.load('jan');
		await second;
		releaseFirst(page([person({ id: 'p1', name: 'First' })]));
		await first;

		expect(store.items.map((p) => p.id)).toEqual(['p2']);
	});

	it('does not put a person created straight into the vault on the list', async () => {
		mocked.get.mockResolvedValue(page([]));
		const store = new People();
		await store.load();
		mocked.post.mockResolvedValue(person({ vault: true }));

		await store.create('Hidden One', true);

		expect(store.items).toEqual([]);
	});

	it('asks the server again when somebody goes into the vault, rather than guessing', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(person({ vault: true }));
		mocked.get.mockResolvedValue(page([]));

		await store.update('p1', 'Jane Doe', true, null);

		expect(store.items).toEqual([]);
	});

	it('hides somebody through their own route rather than through the admin edit', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(undefined);
		const rung = libraryChanges.generation;

		await store.setVault('p1', true);

		expect(mocked.put).toHaveBeenCalledWith('/people/p1/vault', { body: { vault: true } });
		expect(mocked.put, 'the name went back to the server with the flag').not.toHaveBeenCalledWith(
			'/people/p1',
			expect.anything()
		);
		expect(libraryChanges.generation, 'nothing was told what you may see had moved').toBe(rung + 1);
	});

	it('keeps them when the server still lists them, which is what an open vault means', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(person({ vault: true }));
		mocked.get.mockResolvedValue(page([person({ vault: true })]));

		await store.update('p1', 'Jane Doe', true, null);

		expect(
			store.items.map((one) => one.vault),
			'hiding them emptied a screen that can see them'
		).toEqual([true]);
	});

	it('asks for the page it was told to, not always the first', async () => {
		mocked.get.mockResolvedValue(page([person()], 600));
		const store = new People();

		await store.load('', 120, 60);

		expect(mocked.get).toHaveBeenCalledWith('/people', {
			query: { prefix: '', limit: '60', offset: '120', sort: 'largest' }
		});
	});

	it('asks for the order it is showing, so a reload from anywhere keeps it', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();

		await store.load('', 0, 60, 'favorite');
		await store.load();

		expect(mocked.get).toHaveBeenLastCalledWith('/people', {
			query: { prefix: '', limit: '60', offset: '0', sort: 'favorite' }
		});
	});

	it('holds the scoped total, which is what a paginator is drawn from', async () => {
		mocked.get.mockResolvedValue(page([person()], 600));
		const store = new People();

		await store.load();

		expect(store.total).toBe(600);
	});

	it('forgets the total along with the rows', async () => {
		mocked.get.mockResolvedValue(page([person()], 600));
		const store = new People();
		await store.load();

		store.forget();

		expect(store.total).toBe(0);
	});

	it('keeps the count it already had when a name is edited', async () => {
		mocked.get.mockResolvedValue(page([person({ asset_count: 7 })]));
		const store = new People();
		await store.load();
		mocked.put.mockResolvedValue(person({ name: 'Jane D', asset_count: 0 }));

		const updated = await store.update('p1', 'Jane D', false, 'kept');

		expect(updated.asset_count).toBe(7);
	});

	it('asks the server who a term names rather than filtering what it holds', async () => {
		mocked.get.mockResolvedValue({ term: 'JD', people: [person()] });
		const store = new People();

		const match = await store.resolve('JD');

		expect(mocked.get).toHaveBeenCalledWith('/people/resolve', { query: { term: 'JD' } });
		expect(match.people).toEqual([person()]);
	});

	it('matches a typed prefix without regard to case', async () => {
		mocked.get.mockResolvedValue(page([person(), person({ id: 'p2', name: 'Alex' })]));
		const store = new People();
		await store.load();

		expect(store.matching('ja').map((p) => p.id)).toEqual(['p1']);
		expect(store.matching('JA').map((p) => p.id)).toEqual(['p1']);
		expect(store.matching('').length).toBe(2);
	});
});

describe('deleting a site', () => {
	it('deletes a site without asking about usernames, because there are none to ask about', async () => {
		mocked.del.mockResolvedValue(undefined);
		const store = new Sites();

		await store.remove('s1');

		expect(mocked.del).toHaveBeenCalledWith('/sites/s1');
	});
});

describe('the total, and the rows it has to agree with', () => {
	it('moves with a person being made', async () => {
		mocked.get.mockResolvedValue(page([], 0));
		const store = new People();
		await store.load();

		mocked.post.mockResolvedValue(person({ id: 'p9', name: 'New Face' }));
		await store.create('New Face');

		expect(store.items.map((one) => one.id)).toEqual(['p9']);
		expect(store.total).toBe(1);
	});

	it('does not move for one made straight into the vault, which never joins the list', async () => {
		mocked.get.mockResolvedValue(page([], 0));
		const store = new People();
		await store.load();

		mocked.post.mockResolvedValue(person({ id: 'p9', name: 'Concealed', vault: true }));
		await store.create('Concealed', true);

		expect(store.items).toEqual([]);
		expect(store.total).toBe(0);
	});

	it('comes down with a row this page was holding', async () => {
		mocked.get.mockResolvedValue(page([person()], 31));
		const store = new People();
		await store.load();

		mocked.del.mockResolvedValue(undefined);
		await store.remove('p1');

		expect(store.total).toBe(30);
	});

	it('and stays put for a row this page never held', async () => {
		mocked.get.mockResolvedValue(page([person()], 31));
		const store = new People();
		await store.load();

		mocked.del.mockResolvedValue(undefined);
		await store.remove('somewhere-else');

		expect(store.total).toBe(31);
	});
});

describe('the sites wall and a slow answer', () => {
	function site(overrides: Partial<Site> = {}): Site {
		return {
			id: 's1',
			name: 'A site',
			kind: null,
			asset_count: 2,
			people_count: 1,
			site_url: null,
			notes: null,
			cover_asset_id: null,
			cover_upload_id: null,
			favorite: false,
			rating: null,
			vault: false,
			shared: false,
			restricted: false,
			guests_off: false,
			...overrides
		} as Site;
	}

	it('lets a newer response win over one that was slower', async () => {
		let release: (value: unknown) => void = () => {};
		const slow = new Promise((resolve) => {
			release = resolve;
		});
		mocked.get.mockReturnValueOnce(slow as never);
		mocked.get.mockResolvedValueOnce({
			items: [site({ id: 's2', name: 'The newer answer' })],
			total: 1,
			limit: 60,
			offset: 60
		});

		const store = new Sites();
		const first = store.load('largest', 0);
		const second = store.load('largest', 60);
		await second;
		release({ items: [site()], total: 9, limit: 60, offset: 0 });
		await first;

		expect(store.items.map((one) => one.id)).toEqual(['s2']);
		expect(store.total).toBe(1);
	});

	it('and a site being made is not undone by a page already in the air', async () => {
		let release: (value: unknown) => void = () => {};
		const inFlight = new Promise((resolve) => {
			release = resolve;
		});
		mocked.get.mockReturnValueOnce(inFlight as never);

		const store = new Sites();
		const loading = store.load();

		mocked.post.mockResolvedValue(site({ id: 's9', name: 'Just made' }));
		await store.create('Just made');

		const both = [site({ id: 's9', name: 'Just made' }), site()];
		mocked.get.mockResolvedValueOnce({ items: both, total: 2, limit: 60, offset: 0 });
		release({ items: [site()], total: 1, limit: 60, offset: 0 });
		await loading;

		expect(store.items).toEqual(both);
	});
});

describe('the narrowing a wall was loaded with', () => {
	it('sends every value of a repeated facet, not just the last', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();

		await store.load('', 0, 60, 'largest', null, { hair_color: ['BLONDE', 'RED'] });

		expect(mocked.get.mock.calls[0][1]?.query).toMatchObject({
			hair_color: ['BLONDE', 'RED']
		});
	});

	it('keeps it for a reload that was not told about it', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();
		await store.load('', 0, 60, 'largest', null, { linked: ['yes'] });

		await store.load('', 0, 60, 'name_az');

		expect(mocked.get.mock.calls[1][1]?.query).toMatchObject({ linked: ['yes'] });
	});

	it('cannot have its paging displaced by a facet of the same name', async () => {
		mocked.get.mockResolvedValue(page([person()]));
		const store = new People();

		await store.load('', 120, 60, 'largest', null, {
			offset: ['0'],
			limit: ['1']
		} as Record<string, string[]>);

		expect(mocked.get.mock.calls[0][1]?.query).toMatchObject({ offset: '120', limit: '60' });
	});
});

describe('a page asked before a change of this tab', () => {
	it('does not take the heart back from the page asked before it', async () => {
		const store = new People();
		store.items = [person()];
		let answer: (value: unknown) => void = () => undefined;
		mocked.get.mockImplementationOnce(() => new Promise((done) => (answer = done)) as never);
		const reading = store.load();
		mocked.put.mockResolvedValueOnce({ favorite: true } as never);

		await store.setFavorite('p1', true);
		answer(page([person()]));
		await reading;

		expect(store.items[0]?.favorite, 'the page from before the heart was drawn').toBe(true);
	});
});
