/* What the search box does when the server cannot be asked, and the names a form's boxes offer. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { parseQuery, SearchBox, suggestionsFor } from './search.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, del: mocks.del, put: mocks.put }
}));

afterEach(() => {
	vi.useRealTimers();
	vi.resetAllMocks();
});

describe('a query that could not be read', () => {
	it('stays the words that were typed, with nothing made of them', async () => {
		mocks.get.mockRejectedValue(new Error('no'));

		expect(await parseQuery('tags:beach dusk')).toEqual({
			text: 'tags:beach dusk',
			clauses: [],
			terms: {},
			problems: [],
			filters: 0
		});
	});
});

describe('the names offered in a box of a form', () => {
	it('are the matches under its own field, for the letters typed', async () => {
		const matches = [{ value: 'beach' }, { value: 'beachcomber' }];
		mocks.get.mockResolvedValue({ matches });

		expect(await suggestionsFor('tags', ' bea ')).toEqual(matches);

		expect(mocks.get.mock.calls).toEqual([
			['/search/suggest', { query: { field: 'tags', prefix: 'bea' } }]
		]);
	});

	it('are none, and not asked for, before there is a letter', async () => {
		expect(await suggestionsFor('tags', '  ')).toEqual([]);
		expect(mocks.get).not.toHaveBeenCalled();
	});
});

it('empties the list when what was typed could not be asked about', async () => {
	vi.useFakeTimers();
	const box = new SearchBox();
	const recent = [{ kind: 'query', subject: 'dusk', label: 'dusk' }];
	box.suggestions = { ...box.suggestions, recent, for_query: '' };
	expect(box.rows).toHaveLength(1);
	mocks.get.mockRejectedValue(new Error('no'));

	box.suggest('beach');
	await vi.advanceTimersByTimeAsync(1000);

	expect(mocks.get).toHaveBeenCalledTimes(1);
	expect(box.rows).toEqual([]);
	expect(box.describes('beach')).toBe(true);
});
