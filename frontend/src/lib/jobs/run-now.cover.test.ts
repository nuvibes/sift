// SPDX-License-Identifier: AGPL-3.0-or-later
/* The passes under Run task, for an account that may not have them. */
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { loadRunNowGroups, runNowGroups } from './run-now.svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

afterEach(() => {
	get.mockReset();
});

it('offers no pass after a refusal, and does not ask again for each menu that opens', async () => {
	const refused = Promise.reject(new ApiError(403, 'forbidden'));
	get.mockReturnValue(refused);
	loadRunNowGroups();
	await expect(refused).rejects.toThrow('forbidden');
	expect(runNowGroups()).toEqual([]);

	loadRunNowGroups();
	expect(get).toHaveBeenCalledExactlyOnceWith('/importing/run-now');
});
