/* The Nationality box on the People wall sends the codes whose names were typed, never the text,
   so a country past the 200 values held is found by the server. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn(async () => ({ facet: 'country', values: [] })));
vi.mock('$lib/api/client', () => ({ api: { get } }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const { matching } = await import('./facet-counts.svelte');
const { countriesMatching } = await import('$lib/people/countries');

const QUESTION = { noun: 'person' as const, facets: ['country'], query: { gender: 'FEMALE' } };

afterEach(() => get.mockClear());

describe('a column of codes', () => {
	it('is sent the codes whose names hold the words, and the wall it is counted over', async () => {
		await matching(QUESTION, 'country', 'zim', new AbortController().signal);
		expect(get).toHaveBeenCalledTimes(1);
		const [path, { query }] = get.mock.calls[0] as unknown as [string, { query: object }];
		expect(path).toBe('/people/facets');
		expect(query).toMatchObject({ facet: 'country', among: ['ZW'], gender: 'FEMALE', limit: 200 });
		expect(query).not.toHaveProperty('match');
	});

	it('asks nothing when no country is called that', async () => {
		expect(await matching(QUESTION, 'country', 'atlantis', new AbortController().signal)).toEqual(
			[]
		);
		expect(get).not.toHaveBeenCalled();
	});

	it('still sends a named column its words', async () => {
		await matching({ ...QUESTION, facets: ['tags'] }, 'tags', 'cove', new AbortController().signal);
		const [, { query }] = get.mock.calls[0] as unknown as [string, { query: object }];
		expect(query).toMatchObject({ facet: 'tags', match: 'cove' });
		expect(query).not.toHaveProperty('among');
	});
});

describe('the codes a name finds', () => {
	it('match the name anywhere and the code whole, ignoring case', () => {
		expect(countriesMatching('ZAMBIA')).toEqual(['ZM']);
		expect(countriesMatching('zw')).toContain('ZW');
		expect(countriesMatching('guinea')).toEqual(expect.arrayContaining(['GN', 'GQ', 'GW', 'PG']));
		expect(countriesMatching('  ')).toEqual([]);
	});
});
