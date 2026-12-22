// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each press on a facial fingerprints subscription asks of the server. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	checkSubscription,
	pauseSubscription,
	subscribe,
	subscriptions,
	unsubscribe
} from './fingerprint-subscriptions';

beforeEach(() => {
	for (const verb of ['get', 'post', 'patch', 'del'] as const) {
		vi.spyOn(api, verb).mockResolvedValue({ items: [{ id: 's1' }] } as never);
	}
});

afterEach(() => {
	vi.restoreAllMocks();
});

it('reads the list as its rows', async () => {
	expect(await subscriptions()).toEqual([{ id: 's1' }]);
	expect(api.get).toHaveBeenCalledWith('/faces/subscriptions');
});

it('sends the address once, and names a row by its id from then on', async () => {
	await subscribe('Another Studio', 'https://faces.test/file');
	await checkSubscription('s/1');
	await pauseSubscription('s/1', true);
	await unsubscribe('s/1', false);

	expect(vi.mocked(api.post).mock.calls).toEqual([
		[
			'/faces/subscriptions',
			{ body: { name: 'Another Studio', address: 'https://faces.test/file' } }
		],
		['/faces/subscriptions/s%2F1/check']
	]);
	expect(api.patch).toHaveBeenCalledWith('/faces/subscriptions/s%2F1', { body: { paused: true } });
	expect(api.del).toHaveBeenCalledWith('/faces/subscriptions/s%2F1', { query: { keep: false } });
});
