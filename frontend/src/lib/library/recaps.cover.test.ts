// SPDX-License-Identifier: AGPL-3.0-or-later
/* A recap's announcement closed while the server could not take it. */
import { afterEach, expect, it, vi } from 'vitest';
import { Unreachable } from '$lib/api/client';
import { recapShelf } from './recaps.svelte';

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api
}));

afterEach(() => {
	api.get.mockReset();
	api.post.mockReset();
});

it('goes at once, and comes back when the server still announces it', async () => {
	const head = { id: 'r/1', period: 'day:2026-10-07', title: 'Your day', span: '', cards: 4 };
	api.get.mockResolvedValue({ recaps: [head], announced: head });
	await recapShelf.load();
	expect(recapShelf.announced?.id).toBe('r/1');

	api.post.mockRejectedValue(new Unreachable());
	const closing = recapShelf.dismiss('r/1');
	expect(recapShelf.announced).toBeNull();
	await closing;
	expect(api.post).toHaveBeenCalledExactlyOnceWith('/insights/recaps/r%2F1/dismiss');
	expect(recapShelf.announced?.id).toBe('r/1');
});
