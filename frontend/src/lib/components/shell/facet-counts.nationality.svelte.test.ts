/* The Nationality box on the file wall sends the codes whose names were typed, never the text,
   so a country past the 200 values held is found by the server. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn(async () => ({ facet: 'nationality', values: [] })));
vi.mock('$lib/api/client', () => ({ api: { get } }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const { matching, searchedOnTheServer } = await import('./facet-counts.svelte');

const QUESTION = { noun: 'asset' as const, facets: ['nationality'], query: { q: 'tags:x' } };

afterEach(() => get.mockClear());

describe('the file wall Nationality column', () => {
	it('asks the server, which searches every value', () => {
		expect(searchedOnTheServer('asset', 'nationality')).toBe(true);
	});

	it('is sent the codes whose names hold the words, and the wall it is counted over', async () => {
		await matching(QUESTION, 'nationality', 'zim', new AbortController().signal);
		expect(get).toHaveBeenCalledTimes(1);
		const [path, { query }] = get.mock.calls[0] as unknown as [string, { query: object }];
		expect(path).toBe('/assets/facets');
		expect(query).toMatchObject({ facet: 'nationality', among: ['ZW'], q: 'tags:x', limit: 200 });
		expect(query).not.toHaveProperty('match');
	});

	it('asks nothing when no country is called that', async () => {
		expect(
			await matching(QUESTION, 'nationality', 'atlantis', new AbortController().signal)
		).toEqual([]);
		expect(get).not.toHaveBeenCalled();
	});
});
