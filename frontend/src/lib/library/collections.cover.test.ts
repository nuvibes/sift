// SPDX-License-Identifier: AGPL-3.0-or-later
/* Where a new collection lands among the ones on the page. */
import { afterEach, expect, it, vi } from 'vitest';
import { collections, type Collection } from './collections.svelte';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

const named = (id: string, name: string) => ({ id, name }) as Collection;

afterEach(() => {
	post.mockReset();
	collections.items = [];
	collections.total = 0;
});

it('puts it in its place by name, whatever case either is written in', async () => {
	collections.items = [named('c1', 'beach'), named('c2', 'Harbour'), named('c3', 'wren')];
	collections.total = 3;
	post.mockResolvedValue(named('c4', 'Dunes'));
	await collections.create('Dunes');
	expect(collections.items.map((one) => one.name)).toEqual(['beach', 'Dunes', 'Harbour', 'wren']);
	expect(collections.total).toBe(4);
});
