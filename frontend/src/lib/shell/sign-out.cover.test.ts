// SPDX-License-Identifier: AGPL-3.0-or-later
/* What signing out says when the server did not take it. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { goto } from '$app/navigation';
import { ApiError, Unreachable } from '$lib/api/client';
import { faultSaid } from '$lib/api/fault';
import { session } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { signOut } from './sign-out';

const post = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

beforeEach(() => {
	session.viewer = { id: 'u1' } as typeof session.viewer;
});

afterEach(() => {
	session.viewer = null;
	post.mockReset();
	vi.mocked(goto).mockClear();
	vi.restoreAllMocks();
});

it('clears this browser and says so when the server never heard the sign-out', async () => {
	const said = vi.spyOn(toasts, 'show').mockReturnValue(1);
	post.mockRejectedValue(new Unreachable());
	await signOut();
	expect(said).toHaveBeenCalledExactlyOnceWith(
		"You're signed out on this device, but Sift couldn't confirm the sign-out",
		{ tone: 'error', partFailure: expect.any(Unreachable) }
	);
	expect(session.viewer).toBeNull();
	expect(goto).toHaveBeenCalledWith('/');
});

it('says so with the reference when a fault in Sift stopped the sign-out', async () => {
	const reference = '01MAVCFH6DKY83WD2J2A4WV2YS';
	const said = faultSaid(reference);
	post.mockRejectedValue(
		new ApiError(500, said, said, undefined, false, false, undefined, reference)
	);
	await signOut();
	expect(toasts.items.map((one) => [one.message, one.reference])).toEqual([
		[
			`You're signed out on this device, but Sift couldn't confirm the sign-out. Reference: ${reference}.`,
			reference
		]
	]);
	expect(session.viewer).toBeNull();
	toasts.clear();
});

it('says nothing when the server answered that the session had already ended', async () => {
	const said = vi.spyOn(toasts, 'show').mockReturnValue(1);
	post.mockRejectedValue(new ApiError(401, 'unauthorized'));
	await signOut();
	expect(said).not.toHaveBeenCalled();
	expect(session.viewer).toBeNull();
	expect(goto).toHaveBeenCalledWith('/');
});
