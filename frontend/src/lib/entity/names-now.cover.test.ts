// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a thing kept by its id is called now, and what a failed ask leaves alone. */
import { afterEach, expect, it, vi } from 'vitest';
import { Unreachable } from '$lib/api/client';
import { askNames, nameNow } from './names-now.svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

afterEach(() => {
	get.mockReset();
});

it('settles every id asked about: named, or gone', async () => {
	get.mockResolvedValue({ items: [{ id: 't1', name: 'beach' }] });
	await askNames('tag', ['t1', 't2', 't1']);
	expect(get).toHaveBeenCalledExactlyOnceWith('/search/names-now', {
		query: { kind: 'tag', id: ['t1', 't2'] }
	});
	expect(nameNow('tag', 't1')).toBe('beach');
	expect(nameNow('tag', 't2')).toBeNull();
	expect(nameNow('person', 't1')).toBeUndefined();
});

it('calls nothing gone because an ask failed, and keeps the name it had', async () => {
	get.mockResolvedValueOnce({ items: [{ id: 'c1', name: 'dunes' }] });
	await askNames('collection', ['c1']);
	get.mockRejectedValueOnce(new Unreachable());
	await askNames('collection', ['c1', 'c2']);
	expect(nameNow('collection', 'c1')).toBe('dunes');
	expect(nameNow('collection', 'c2')).toBeUndefined();
});
