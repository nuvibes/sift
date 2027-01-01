// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Tags } from '$lib/entity/tags.svelte';
import { CardPaging } from '$lib/grid/cards.svelte';
import { Collections } from '$lib/library/collections.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { People, Sites, type Person } from '$lib/people/people.svelte';

type Row = Pick<Person, 'id' | 'name' | 'asset_count'> & Record<string, unknown>;

const BEFORE: Row = { id: 'a', name: 'pier', asset_count: 3, favorite: false, rating: null };
const picture = new File(['x'], 'cover.png');

let held: Row[];

const page = () => ({
	items: held.map((one) => ({ ...one })),
	total: held.length,
	offset: 0,
	limit: 60
});

function writes(change: Partial<Row>): () => Promise<never> {
	return async () => {
		held = held.map((one) => ({ ...one, ...change }));
		return { ...held[0] } as never;
	};
}

function theFirstPageIsLate(): () => void {
	let release = () => {};
	vi.mocked(api.get).mockImplementationOnce(() => {
		const old = page();
		return new Promise((resolve) => (release = () => resolve(old as never)));
	});
	return () => release();
}

beforeEach(() => {
	held = [BEFORE];
	vi.spyOn(api, 'get').mockImplementation(async () => page() as never);
	for (const verb of ['post', 'put', 'del'] as const) vi.spyOn(api, verb);
});

afterEach(() => vi.restoreAllMocks());

const COVER = { cover_asset_id: 'f1' };
const RECORD = { name: 'quay', description: '', category: '', aliases: [], parent: '' };

type Case<S> = [string, 'put' | 'post', Partial<Row>, (store: S) => Promise<unknown>];

const collectionWrites: Array<Case<Collections>> = [
	['a favorite', 'put', { favorite: true }, (one) => one.setFavorite('a', true)],
	['a rating', 'put', { rating: 5 }, (one) => one.setRating('a', 5)],
	['a cover', 'put', COVER, (one) => one.setCover('a', 'f1')],
	['a picture for its cover', 'post', COVER, (one) => one.uploadCover('a', picture)]
];
const tagWrites: Array<Case<Tags>> = [
	['a favorite', 'put', { favorite: true }, (one) => one.setFavorite('a', true)],
	['a rating', 'put', { rating: 5 }, (one) => one.setRating('a', 5)],
	['a name', 'put', { name: 'quay' }, (one) => one.rename('a', 'quay')],
	['a record', 'put', { name: 'quay' }, (one) => one.update('a', RECORD)],
	['a cover', 'put', COVER, (one) => one.setCover('a', 'f1')],
	['a picture for its cover', 'post', COVER, (one) => one.uploadCover('a', picture)]
];
const personWrites: Array<Case<People>> = [
	['a favorite', 'put', { favorite: true }, (one) => one.setFavorite('a', true)],
	['a rating', 'put', { rating: 5 }, (one) => one.setRating('a', 5)],
	['a name', 'put', { name: 'quay' }, (one) => one.update('a', 'quay', false)],
	['a cover', 'put', COVER, (one) => one.setCover('a', 'f1')],
	['a picture for its cover', 'post', COVER, (one) => one.uploadCover('a', picture)]
];
const siteWrites: Array<Case<Sites>> = [
	['a favorite', 'put', { favorite: true }, (one) => one.setFavorite('a', true)],
	['a rating', 'put', { rating: 5 }, (one) => one.setRating('a', 5)],
	['a name', 'put', { name: 'quay' }, (one) => one.save('a', 'quay')],
	['its notes', 'put', { notes: 'by the sea' }, (one) => one.setDetails('a', 'by the sea')],
	['a cover', 'put', COVER, (one) => one.setCover('a', 'f1')],
	['a picture for its cover', 'post', COVER, (one) => one.uploadCover('a', picture)]
];

interface Store {
	items: unknown[];
	loading: boolean;
	load(): Promise<void>;
	fill(paging: CardPaging): Promise<void>;
}

const READS: Array<[string, (store: Store) => Promise<void>]> = [
	['a page', (store) => store.load()],
	['a wall', (store) => store.fill(new CardPaging(60))]
];

function everyWrite<S extends Store>(name: string, make: () => S, cases: Array<Case<S>>): void {
	describe.each(READS)(`${name}: %s on its way`, (_, read) => {
		it.each(cases)('does not undo %s', async (_what, verb, change, write) => {
			vi.mocked(api[verb]).mockImplementation(writes(change));
			const release = theFirstPageIsLate();
			const store = make();

			const reading = read(store);
			await write(store);
			release();
			await reading;

			expect(store.items).toEqual([expect.objectContaining(change)]);
			expect(store.loading).toBe(false);
		});

		it('ends its loading when something was created meanwhile, with both on it', async () => {
			vi.mocked(api.post).mockImplementation(async () => {
				const made = { ...BEFORE, id: 'b', name: 'quay' };
				held = [...held, made];
				return made as never;
			});
			const release = theFirstPageIsLate();
			const store = make() as S & { create(name: string): Promise<unknown>; loaded: boolean };

			const reading = read(store);
			await store.create('quay');
			release();
			await reading;

			expect(store.items).toEqual(held.map((one) => expect.objectContaining({ id: one.id })));
			expect([store.loading, store.loaded]).toEqual([false, true]);
		});
	});
}

everyWrite('Collections', () => new Collections(), collectionWrites);
everyWrite('Tags', () => new Tags(), tagWrites);
everyWrite('People', () => new People(), personWrites);
everyWrite('Sites', () => new Sites(), siteWrites);

describe('a Photo Set made while the list is on its way', () => {
	it('leaves no loading behind', async () => {
		vi.mocked(api.post).mockImplementation(async () => {
			const made = { ...BEFORE, id: 'b', name: 'quay' };
			held = [...held, made];
			return made as never;
		});
		const release = theFirstPageIsLate();

		const reading = photoSets.load();
		await photoSets.create('quay');
		release();
		await reading;

		expect(photoSets.items.map((one) => one.id)).toEqual(['a', 'b']);
		expect(photoSets.loading).toBe(false);
	});
});

describe.each([
	['People', () => new People()],
	['Sites', () => new Sites()]
] as const)('a favorite that %s could not save', (_, make) => {
	it('puts back that one answer, and not the page that came meanwhile', async () => {
		const store = make();
		await store.load();
		let refuse: (error: Error) => void = () => {};
		vi.mocked(api.put).mockImplementation(() => new Promise((_ok, no) => (refuse = no)));

		const saving = store.setFavorite('a', true);
		held = [
			{ ...BEFORE, name: 'quay' },
			{ ...BEFORE, id: 'b' }
		];
		await store.load();
		refuse(new Error('down'));
		await expect(saving).rejects.toThrow('down');

		expect(store.items).toMatchObject([{ id: 'a', name: 'quay', favorite: false }, { id: 'b' }]);
	});
});
