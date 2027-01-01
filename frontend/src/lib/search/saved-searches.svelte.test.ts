import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, patch: mocks.patch, del: mocks.del }
}));

import { libraryChanges, mine } from '$lib/library/changes.svelte';

import { asAQuestion, goneLabel, keptValueLabel, savedSearches } from './saved-searches.svelte';

const BEACH = { id: 's-1', name: 'Beach', query: 'tags=beach&type=video' };
const DOGS = { id: 's-2', name: 'Dogs', query: 'tags=dog' };

beforeEach(() => {
	vi.clearAllMocks();
	mocks.get.mockResolvedValue({ items: [] });
	mocks.post.mockResolvedValue({});
	mocks.patch.mockResolvedValue({});
	mocks.del.mockResolvedValue({});
	savedSearches.items = [];
	savedSearches.loaded = false;
	savedSearches.busy = false;
});

it('saves a question, not a place in the answer', () => {
	expect(asAQuestion('tags=beach&from=01HX0&offset=57&type=video')).toBe('tags=beach&type=video');
	expect(asAQuestion('tags=beach')).toBe('tags=beach');
	expect(asAQuestion('')).toBe('');
});

it('strips the position off before the query is sent to be kept', async () => {
	mocks.post.mockResolvedValue(undefined);
	mocks.get.mockResolvedValue({ items: [] });

	await savedSearches.save('Beach', 'tags=beach&from=01HX0&offset=57');

	expect(mocks.post).toHaveBeenCalledWith('/search/saved', {
		body: { name: 'Beach', kind: 'asset', query: 'tags=beach' }
	});
});

it('asks the server once however many times the modal is opened', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH] });

	await savedSearches.ensure();
	await savedSearches.ensure();

	expect(mocks.get).toHaveBeenCalledTimes(1);
	expect(savedSearches.items).toEqual([BEACH]);
	expect(savedSearches.loaded).toBe(true);
});

it('does not ask a second time while the first answer is still coming', async () => {
	let settle!: (value: { items: (typeof BEACH)[] }) => void;
	mocks.get.mockReturnValueOnce(new Promise((resolve) => (settle = resolve)));

	const first = savedSearches.ensure();
	const second = savedSearches.ensure();
	settle({ items: [BEACH] });
	await Promise.all([first, second]);

	expect(mocks.get).toHaveBeenCalledTimes(1);
});

it('stops saying it is busy even when the read fails', async () => {
	mocks.get.mockRejectedValue(new Error('no'));

	await expect(savedSearches.reload()).rejects.toThrow();

	expect(savedSearches.busy).toBe(false);
	expect(savedSearches.loaded).toBe(false);
});

it('reloads after a save rather than adding a row of its own', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH] });

	await savedSearches.save('Beach', 'tags=beach&type=video');

	expect(mocks.post).toHaveBeenCalledWith('/search/saved', {
		body: { name: 'Beach', kind: 'asset', query: 'tags=beach&type=video' }
	});
	expect(savedSearches.items).toEqual([BEACH]);
});

it('moves a label immediately, keeping the query it points at', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH, DOGS] });
	await savedSearches.ensure();

	await savedSearches.rename('s-1', 'Seaside');

	expect(mocks.patch).toHaveBeenCalledWith('/search/saved/s-1', { body: { name: 'Seaside' } });
	expect(savedSearches.items).toEqual([{ ...BEACH, name: 'Seaside' }, DOGS]);
});

it('puts the old name back when the rename is refused, and says so', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH, DOGS] });
	await savedSearches.ensure();
	mocks.patch.mockRejectedValue(new Error('no'));

	await expect(savedSearches.rename('s-1', 'Seaside')).rejects.toThrow();

	expect(savedSearches.items).toEqual([BEACH, DOGS]);
});

it('takes a row out immediately and tells the server after', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH, DOGS] });
	await savedSearches.ensure();

	await savedSearches.remove('s-1');

	expect(savedSearches.items).toEqual([DOGS]);
	expect(mocks.del).toHaveBeenCalledWith('/search/saved/s-1');
});

it('does not put a deleted row back from a read that began before the delete', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH, DOGS] });
	await savedSearches.ensure();
	let answerTheOldList: (value: { items: (typeof BEACH)[] }) => void = () => {};
	mocks.get.mockImplementationOnce(() => new Promise((resolve) => (answerTheOldList = resolve)));
	mocks.get.mockResolvedValue({ items: [DOGS] });
	const read = savedSearches.reload();

	await savedSearches.remove('s-1');
	answerTheOldList({ items: [BEACH, DOGS] });
	await read;

	expect(savedSearches.items).toEqual([DOGS]);
	expect(mocks.get).toHaveBeenCalledTimes(3);
});

it('brings the list up to date when the same account writes one somewhere else', async () => {
	mocks.get.mockResolvedValue({ items: [BEACH] });
	await savedSearches.ensure();
	mocks.get.mockResolvedValue({ items: [BEACH, DOGS] });

	mine.changed();
	await vi.waitFor(() => expect(savedSearches.items).toEqual([BEACH, DOGS]));

	expect(mocks.get).toHaveBeenCalledTimes(2);
});

it('asks for nothing when the list has never been opened', async () => {
	expect(savedSearches.loaded).toBe(false);

	mine.changed();
	await Promise.resolve();

	expect(mocks.get).not.toHaveBeenCalled();
});

const GONE_ID = '01J5T6R7S8XYZ3ABCDEFGH4JK5';

it('keeps the words for what the address cannot say, and forgets them on the next load', async () => {
	mocks.get.mockResolvedValue({
		items: [
			{
				...BEACH,
				query: `tags=${GONE_ID}|harbour&people=01M1DWM88BX1MPCXPAXEQRVCWY`,
				named: [
					{ field: 'tags', value: GONE_ID, name: null },
					{ field: 'tags', value: 'harbour', name: null },
					{ field: 'people', value: '01M1DWM88BX1MPCXPAXEQRVCWY', name: 'Ada Twin' }
				]
			}
		]
	});
	await savedSearches.ensure();

	expect(keptValueLabel('tags', GONE_ID)).toBe('a Tag that no longer exists');
	expect(keptValueLabel('tags', 'harbour')).toBe('a Tag named harbour no longer exists');
	expect(keptValueLabel('people', '01M1DWM88BX1MPCXPAXEQRVCWY')).toBe('Ada Twin');

	mocks.get.mockResolvedValue({ items: [BEACH] });
	await savedSearches.reload();
	expect(keptValueLabel('tags', GONE_ID)).toBeUndefined();
});

it("names a gone thing by its kind, in the screen's words", () => {
	expect(goneLabel('platforms', GONE_ID)).toBe('a Site that no longer exists');
	expect(goneLabel('people', GONE_ID)).toBe('a Person who no longer exists');
	expect(goneLabel('photo_sets', 'Pier')).toBe('a Photo Set named Pier no longer exists');
});

it('reads the list again when something in the library is renamed', async () => {
	mocks.get.mockResolvedValue({ items: [{ ...BEACH, query: 'tags=harbour' }] });
	await savedSearches.ensure();
	mocks.get.mockResolvedValue({ items: [{ ...BEACH, query: 'tags=quayside' }] });

	libraryChanges.changed();
	await vi.waitFor(() => expect(savedSearches.items[0]?.query).toBe('tags=quayside'));
});
