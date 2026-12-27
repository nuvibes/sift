// SPDX-License-Identifier: AGPL-3.0-or-later
/* Who is signed in, where the server's answer is not one about that. */
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, Unreachable } from '$lib/api/client';
import { needsSetup, session } from './session.svelte';
import { DRAW_WAIT_MS } from './unreachable';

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

const ada = { id: 'u1', role: 'admin', csrf_token: 't' };

it("asks a page's first question again after a lost answer, three times in all", async () => {
	vi.useFakeTimers();
	try {
		get.mockRejectedValueOnce(new Unreachable()).mockResolvedValue(ada);
		const begun = session.begin();
		await vi.advanceTimersByTimeAsync(500);
		await begun;
		expect(get).toHaveBeenCalledTimes(2);
		expect(session.isSignedIn).toBe(true);

		session.viewer = undefined;
		get.mockReset().mockRejectedValue(new ApiError(503, 'starting'));
		const failed = expect(session.begin()).rejects.toThrow('starting');
		await vi.advanceTimersByTimeAsync(2500);
		await failed;
		expect(get).toHaveBeenCalledTimes(3);
	} finally {
		vi.useRealTimers();
	}
});

it('asks once where the answer is about who asked', async () => {
	get.mockRejectedValue(new ApiError(403, 'not from here'));
	await expect(session.begin()).rejects.toThrow('not from here');
	get.mockRejectedValue(new ApiError(401, 'not signed in'));
	await session.begin();
	expect(session.viewer).toBeNull();
	expect(get).toHaveBeenCalledTimes(2);
});

it('gives up on whether Sift is set up, so the sign-in form can be drawn', async () => {
	vi.useFakeTimers();
	try {
		get.mockReturnValue(new Promise(() => {}));
		const asked = expect(needsSetup()).rejects.toBeInstanceOf(Unreachable);
		await vi.advanceTimersByTimeAsync(DRAW_WAIT_MS);
		await asked;
	} finally {
		vi.useRealTimers();
	}
});
