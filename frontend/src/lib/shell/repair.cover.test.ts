// SPDX-License-Identifier: AGPL-3.0-or-later
/* Asking for a repair of the library, and how one stands. */
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, Unreachable } from '$lib/api/client';
import { askRepair, IDLE, repairState } from './repair';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api
}));

afterEach(() => {
	api.get.mockReset();
	api.post.mockReset();
});

it('answers with the repair the press started', async () => {
	const started = { state: 'running', step: 'checking', seconds_left: 40 };
	api.post.mockResolvedValue(started);
	await expect(askRepair()).resolves.toEqual(started);
	expect(api.post).toHaveBeenCalledExactlyOnceWith('/library/repair');
});

it('hands a refused press on to whoever pressed', async () => {
	const refusal = new ApiError(409, 'conflict', 'A repair is already running.');
	api.post.mockRejectedValue(refusal);
	await expect(askRepair()).rejects.toBe(refusal);
});

it('reads as idle while the server cannot be asked', async () => {
	api.get.mockRejectedValue(new Unreachable());
	await expect(repairState()).resolves.toEqual(IDLE);
});
