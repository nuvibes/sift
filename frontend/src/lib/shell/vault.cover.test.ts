// SPDX-License-Identifier: AGPL-3.0-or-later
/* A PIN that could not be set for a reason that is neither the password nor the PIN. */
import { afterEach, expect, it, vi } from 'vitest';
import { Unreachable } from '$lib/api/client';
import { Vault } from './vault.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api
}));

afterEach(() => {
	api.get.mockReset();
	api.put.mockReset();
});

it('hands the failure on, and does not take the PIN as set', async () => {
	const vault = new Vault();
	const failure = new Unreachable();
	api.put.mockRejectedValue(failure);
	await expect(vault.setPin('135790', 'harbour')).rejects.toBe(failure);
	expect(vault.pinSet).toBe(false);
	expect(api.get).not.toHaveBeenCalled();
});
