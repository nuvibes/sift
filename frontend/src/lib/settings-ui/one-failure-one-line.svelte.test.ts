/* A first read that failed is said in the list's own place and nowhere else: the panes that drew
 * the store's problem at the top as well said one failure twice. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api } from '$lib/api/client';
import { Backup } from './backup-state.svelte';
import { Tidy } from './tidy.svelte';

const refused = new ApiError(503, 'Busy.', 'The library is busy.');

beforeEach(() => {
	vi.spyOn(api, 'get').mockRejectedValue(refused);
	vi.spyOn(api, 'post').mockRejectedValue(refused);
});

afterEach(() => vi.restoreAllMocks());

describe.each([
	['Backup', () => new Backup()],
	['Maintenance', () => new Tidy()]
])('%s', (_name, make) => {
	it('keeps a failed first read for the list, and says a later one', async () => {
		const store = make();
		await store.load();
		expect([store.loaded, store.problem]).toEqual([false, null]);
		expect(store.failure).toBe(refused);

		store.loaded = true;
		await store.load();
		expect(store.problem).toBe('The library is busy.');
	});
});
