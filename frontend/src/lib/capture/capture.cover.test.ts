// SPDX-License-Identifier: AGPL-3.0-or-later
/* A typed link that could not be added. */
import { afterEach, expect, it, vi } from 'vitest';
import { ApiError, Unreachable } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { capture } from './capture.svelte';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

afterEach(() => {
	post.mockReset();
	vi.restoreAllMocks();
});

it("says the server's own reason, and never that it is downloading", async () => {
	const said = vi.spyOn(toasts, 'show').mockReturnValue(1);
	post.mockRejectedValue(new ApiError(422, 'refused', 'That address has no file in it.'));
	await capture.submitUrl('https://example.test/beach');
	expect(said).toHaveBeenCalledExactlyOnceWith('That address has no file in it.', {
		tone: 'error'
	});
});

it('says Sift could not be reached when nothing answered', async () => {
	const said = vi.spyOn(toasts, 'show').mockReturnValue(1);
	post.mockRejectedValue(new Unreachable());
	await capture.submitUrl('https://example.test/beach');
	expect(said).toHaveBeenCalledExactlyOnceWith(UNREACHABLE, { tone: 'error' });
});
