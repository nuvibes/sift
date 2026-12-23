// SPDX-License-Identifier: AGPL-3.0-or-later
/* A delete handed to a task, when the person who pressed it signs out before it ends. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { filesLeaving } from '$lib/library/changes.svelte';
import { stopAccountScopedReaders } from '$lib/shell/account-scoped';
import { toasts } from '$lib/shell/toasts.svelte';
import { deletes, FOLLOW_EVERY_MS } from './actions.svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

beforeEach(() => {
	vi.useFakeTimers();
	vi.mocked(api.post).mockResolvedValue({ state: 'running', progress: 0.5, gone: [] } as never);
});
afterEach(() => {
	vi.useRealTimers();
	vi.clearAllMocks();
});

it('is asked about no more after a sign-out, and its toast and its hold on the files go', async () => {
	filesLeaving.hold(['a', 'b']);
	deletes.follow([{ jobId: 'job', ids: ['a', 'b'] }], 'sift');
	await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
	expect(api.post).toHaveBeenCalledTimes(1);
	expect(toasts.items.map((one) => one.message)).toEqual(['Removing 1 of 2 files from Sift']);

	stopAccountScopedReaders();
	await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS * 3);
	expect(api.post).toHaveBeenCalledTimes(1);
	expect(toasts.items).toEqual([]);
	expect(filesLeaving.size).toBe(0);

	/* The next delete is counted on its own, under a toast of its own. */
	deletes.follow([{ jobId: 'job-2', ids: ['c'] }], 'sift');
	expect(toasts.items.map((one) => one.message)).toEqual(['Removing 0 of 1 files from Sift']);
	stopAccountScopedReaders();
	await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
});
