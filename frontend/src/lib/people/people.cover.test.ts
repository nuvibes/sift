// SPDX-License-Identifier: AGPL-3.0-or-later
/* Where a new or renamed name lands in the list on screen. */
import { beforeEach, expect, it, vi } from 'vitest';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

import { api } from '$lib/api/client';
import { People, Sites, type Person, type Site } from './people.svelte';

const mocked = vi.mocked(api);
const person = (name: string, asset_count: number) =>
	({ id: name, name, asset_count, vault: false }) as Person;
const site = (name: string) => ({ id: name, name, asset_count: 1, people_count: 0 }) as Site;

beforeEach(() => vi.resetAllMocks());

it('puts a new person after those with more files, by name among those with as many', async () => {
	const people = new People();
	people.items = [person('wren', 9), person('adder', 0), person('Finch', 0)];
	mocked.post.mockResolvedValue(person('curlew', 0));
	await people.create('curlew');
	expect(people.items.map((one) => one.name)).toEqual(['wren', 'adder', 'curlew', 'Finch']);
});

it('puts a new Site by its name, whatever its case, and a renamed one where it now belongs', async () => {
	const sites = new Sites();
	sites.items = [site('adder'), site('Finch')];
	mocked.post.mockResolvedValue(site('curlew'));
	await sites.create('curlew');
	expect(sites.items.map((one) => one.name)).toEqual(['adder', 'curlew', 'Finch']);

	mocked.put.mockResolvedValue({ ...site('adder'), name: 'wren' });
	await sites.save('adder', 'wren');
	expect(sites.items.map((one) => one.name)).toEqual(['curlew', 'Finch', 'wren']);
});
