// SPDX-License-Identifier: AGPL-3.0-or-later
/* Who is signed in, where the server's answer is not one about that. */
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, Unreachable } from '$lib/api/client';
import { session } from './session.svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

afterEach(() => {
	get.mockReset();
	session.viewer = undefined;
});

it('signs nobody out because the server did not answer, and says the failure', async () => {
	session.viewer = { id: 'u1', role: 'admin' } as typeof session.viewer;
	const failure = new Unreachable();
	get.mockRejectedValue(failure);
	await expect(session.load()).rejects.toBe(failure);
	expect(session.isSignedIn).toBe(true);
});

it('still does not know who it is when the first ask fails', async () => {
	get.mockRejectedValue(new ApiError(500, 'broken'));
	await expect(session.load()).rejects.toThrow('broken');
	expect(session.viewer).toBeUndefined();
});
