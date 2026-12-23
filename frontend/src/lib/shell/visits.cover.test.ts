// SPDX-License-Identifier: AGPL-3.0-or-later
/* A page shown again while it is still open, after a reload that kept something unreadable, and a
 * file opened from a search. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post }
}));

import { session } from './session.svelte';
import { noteSearchOpen, noteWhere, visits } from './visits';

const search = (words = '') => new URLSearchParams(words);
const at = (route: string | null) =>
	noteWhere({ route, params: {}, search: search(), covered: false });

beforeEach(() => {
	post.mockReset().mockResolvedValue(undefined);
	session.viewer = { id: 'u1', locked: false } as typeof session.viewer;
});

afterEach(async () => {
	at(null);
	await visits.flush(true);
	session.viewer = null;
	sessionStorage.clear();
});

it('is one visit however often the page says where it is, and starts afresh after a bad reload', async () => {
	sessionStorage.setItem('sift.visit.open', '{not kept');
	at('/favorites');
	at('/favorites');
	await visits.flush(true);
	expect(post).toHaveBeenCalledTimes(1);
	const [path, sent] = post.mock.calls[0];
	expect(path).toBe('/insights/visits');
	expect(sent.body.visits).toHaveLength(1);
	expect(sent.body.visits[0]).toMatchObject({ place: 'wall', ref: 'favorites' });
	expect(JSON.parse(sessionStorage.getItem('sift.visit.open')!).id).toBe(sent.body.visits[0].id);
});

it('notes the words a file was opened from, and lets a refusal go', async () => {
	post.mockRejectedValue(new Error('no'));
	noteSearchOpen('/browse', search('q= beach '), 'a1');
	expect(post.mock.calls).toEqual([
		['/search/opened', { body: { query: 'beach', asset_id: 'a1' } }]
	]);
	await Promise.allSettled(post.mock.results.map((one) => one.value));

	noteSearchOpen('/browse', search(), 'a1');
	noteSearchOpen('/favorites', search('q=beach'), 'a1');
	expect(post).toHaveBeenCalledTimes(1);
});
