// SPDX-License-Identifier: AGPL-3.0-or-later
/* Locking where the server does not answer: this browser still ends up at the door. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	post: vi.fn(),
	goto: vi.fn(async () => {}),
	load: vi.fn(),
	forget: vi.fn(),
	close: vi.fn()
}));
vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/api/client', () => ({ api: { post: mocks.post } }));
vi.mock('$lib/shell/session.svelte', () => ({
	session: { load: mocks.load, forget: mocks.forget }
}));
vi.mock('$lib/shell/vault.svelte', () => ({ vault: { sessionLocked: vi.fn() } }));
vi.mock('$lib/player/mini.svelte', () => ({ mini: { close: mocks.close } }));

import { lockSift } from './lock-sift';

beforeEach(() => {
	vi.clearAllMocks();
	mocks.post.mockReset();
});

it.each([
	['takes the sign-out instead', () => mocks.post.mockResolvedValueOnce(undefined)],
	['takes neither', () => mocks.post.mockRejectedValueOnce(new Error('no'))]
])('signs this browser out where the server %s', async (_what, thenAnswer) => {
	mocks.post.mockRejectedValueOnce(new Error('no'));
	thenAnswer();
	await lockSift();
	expect(mocks.post.mock.calls.map(([path]) => path)).toEqual(['/auth/lock', '/auth/logout']);
	expect(mocks.close).toHaveBeenCalledTimes(1);
	expect(mocks.forget).toHaveBeenCalledTimes(1);
	expect(mocks.goto).toHaveBeenCalledWith('/login', { replace: true });
});
