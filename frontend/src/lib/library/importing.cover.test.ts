// SPDX-License-Identifier: AGPL-3.0-or-later
/* Offering again the files a Build gave up on. */
import { afterEach, expect, it, vi } from 'vitest';
import { retryBuild } from './importing';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

afterEach(() => {
	post.mockReset();
});

it('asks for the ticked products only, and answers with how many files each forgot', async () => {
	post.mockResolvedValue({ forgotten: { thumbs: 4 } });
	await expect(retryBuild(['thumbs'])).resolves.toEqual({ forgotten: { thumbs: 4 } });
	expect(post).toHaveBeenCalledExactlyOnceWith('/importing/build/retry', {
		body: { products: ['thumbs'] }
	});
});
