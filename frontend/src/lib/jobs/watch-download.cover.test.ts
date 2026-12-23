// SPDX-License-Identifier: AGPL-3.0-or-later
/* A download being followed when the session it was started in ends. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

import { api } from '$lib/api/client';
import { stopAccountScopedReaders } from '$lib/shell/account-scoped';
import { DownloadWatch } from './watch-download.svelte';

const mocked = vi.mocked(api);

beforeEach(() => {
	vi.useFakeTimers();
	mocked.get.mockReset();
});
afterEach(() => vi.useRealTimers());

it('is let go with nothing said, and picked up again by the next session', async () => {
	const finished = vi.fn(async () => 'It landed.');
	const watch = new DownloadWatch('fetch_weights', finished);
	watch.follow('j1', 'running', 0.4);
	stopAccountScopedReaders();
	await vi.advanceTimersByTimeAsync(10_000);
	expect(mocked.get).not.toHaveBeenCalled();
	expect([watch.running, watch.state, watch.outcome]).toEqual([false, null, null]);
	expect(finished).not.toHaveBeenCalled();

	mocked.get.mockResolvedValue({ jobs: [{ id: 'j1', state: 'running', progress: 0.6 }] });
	await watch.resume();
	expect([watch.jobId, watch.fraction]).toEqual(['j1', 0.6]);
});
