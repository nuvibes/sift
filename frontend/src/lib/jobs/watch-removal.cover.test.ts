// SPDX-License-Identifier: AGPL-3.0-or-later
/* A deletion refused at the press. */
import { beforeEach, expect, it, vi } from 'vitest';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { faceRemoval, RemovalWatch } from './watch-removal.svelte';

beforeEach(() => {
	show.mockReset();
});

it('says at the press that it could not be done, and follows nothing', () => {
	faceRemoval.couldNotStart();
	expect(faceRemoval.running).toBe(false);
	expect(faceRemoval.succeeded).toBe(false);
	expect(faceRemoval.outcome).toBe("Sift couldn't delete face data");
	expect(show.mock.calls).toEqual([["Sift couldn't delete face data", { tone: 'error' }]]);
});

it('says the reason it is given in place of its own words', () => {
	const watch = new RemovalWatch('semantic_forget', 'Deleted', 'Not deleted');
	watch.couldNotStart('Enter your password first');
	expect(watch.outcome).toBe('Enter your password first');
	expect(show).toHaveBeenCalledWith('Enter your password first', { tone: 'error' });
});
