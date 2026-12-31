/*
 * Swap mode's picks: one list for the window, a pick made again takes it out, leaving the mode
 * abandons the offer, and the server's ceiling is kept here too.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import { pieceOf, wordsOf } from '$lib/components/common/toast-pieces';
import { KEPT_AS, MOST_PICKS, swapIsFull, swapMode } from './mode.svelte';

afterEach(() => {
	swapMode.leave();
	swapMode.adopt(null, false);
	sessionStorage.clear();
});

describe('swapMode', () => {
	it('picks, unpicks, and builds what the server is sent', () => {
		swapMode.enter();
		swapMode.toggle({ kind: 'person', id: 'p1', name: 'Ava Example' });
		swapMode.toggle({ kind: 'asset', id: 'a1', name: 'harbor-walk.mp4' });
		expect(swapMode.has('person', 'p1')).toBe(true);
		// The same id as another kind is another thing.
		expect(swapMode.has('site', 'p1')).toBe(false);
		expect(swapMode.chosen()).toEqual([
			{ kind: 'person', id: 'p1' },
			{ kind: 'asset', id: 'a1' }
		]);

		swapMode.toggle({ kind: 'person', id: 'p1', name: 'Ava Example' });
		expect(swapMode.has('person', 'p1')).toBe(false);
		expect(swapMode.chosen()).toEqual([{ kind: 'asset', id: 'a1' }]);
	});

	it('leaving the mode abandons the picks', () => {
		swapMode.enter();
		swapMode.toggle({ kind: 'tag', id: 't1', name: 'beach' });
		swapMode.leave();
		expect(swapMode.on).toBe(false);
		expect(swapMode.picks).toEqual([]);
	});

	it('refuses a pick past the ceiling the server holds a swap to', () => {
		// Filled in one step: a thousand single picks each copy the list and time out on a busy machine.
		swapMode.enter();
		const full = Array.from({ length: MOST_PICKS }, (_, at) => ({
			kind: 'asset' as const,
			id: `a${at}`,
			name: `file ${at}`
		}));
		expect(swapMode.takeMany(full)).toEqual([]);
		expect(swapMode.toggle({ kind: 'asset', id: 'one-more', name: 'one more' })).toBe(false);
		expect(swapMode.picks).toHaveLength(MOST_PICKS);
	});

	it('holds as many files as a wall lets a person select at once', () => {
		expect(MOST_PICKS).toBe(1000);
	});

	it('takes many picks in one step, and gives back the ones past the ceiling', () => {
		swapMode.enter();
		const many = Array.from({ length: MOST_PICKS + 3 }, (_, at) => ({
			kind: 'asset' as const,
			id: `a${at}`,
			name: `file ${at}`
		}));
		expect(swapMode.takeMany(many)).toEqual(many.slice(MOST_PICKS));
		expect(swapMode.picks).toHaveLength(MOST_PICKS);
		// Held already: nothing new, nothing refused.
		expect(swapMode.takeMany(many.slice(0, 5))).toEqual([]);
	});

	it('names what a full swap left out, and a press names more of many', () => {
		const left = Array.from({ length: 1200 }, (_, at) => ({
			kind: 'asset' as const,
			id: `a${at}`,
			name: `clip-${at}.mp4`
		}));
		const one = swapIsFull(left.slice(0, 1));
		expect(wordsOf(one)).toBe(
			"You can offer up to 1,000 things in a Swap, so clip-0.mp4 wasn't added."
		);
		expect(one[1]).toMatchObject({ kind: 'asset', id: 'a0' });
		expect(wordsOf(swapIsFull(left.slice(0, 2)))).toContain(
			"so clip-0.mp4 and clip-1.mp4 weren't added."
		);
		const many = swapIsFull(left);
		expect(wordsOf(many)).toContain("so clip-0.mp4 and 1,199 more weren't added.");
		const { rest } = pieceOf(many[2]);
		expect(rest.filter((run) => run.kind === 'asset')).toHaveLength(20);
		expect(rest.at(-1)?.text).toBe('1,179 more');
	});

	it('keeps a picked folder across a full page load', async () => {
		swapMode.adopt('admin-1', true);
		swapMode.enter();
		swapMode.toggle({ kind: 'folder', id: 'f1', name: 'Holiday' });

		vi.resetModules();
		const fresh = (await import('./mode.svelte')).swapMode;
		fresh.adopt('admin-1', true);

		expect(fresh.has('folder', 'f1')).toBe(true);
	});

	it('comes back after a full page load, for the admin who made the picks', async () => {
		swapMode.adopt('admin-1', true);
		swapMode.enter();
		swapMode.toggle({ kind: 'person', id: 'p1', name: 'Ava Example' });
		swapMode.toggle({ kind: 'asset', id: 'a1', name: 'harbor-walk.mp4' });

		// A full load runs the module again from nothing; only the tab's storage is left.
		vi.resetModules();
		const fresh = (await import('./mode.svelte')).swapMode;
		expect(fresh.on).toBe(false);
		fresh.adopt('admin-1', true);

		expect(fresh.on).toBe(true);
		expect(fresh.chosen()).toEqual([
			{ kind: 'person', id: 'p1' },
			{ kind: 'asset', id: 'a1' }
		]);
	});

	it('writes each pick down as it is made, and leaving throws it away', () => {
		swapMode.adopt('admin-1', true);
		swapMode.enter();
		swapMode.toggle({ kind: 'tag', id: 't1', name: 'beach' });

		const kept = JSON.parse(sessionStorage.getItem(KEPT_AS) ?? 'null');
		expect(kept).toEqual({ user: 'admin-1', picks: [{ kind: 'tag', id: 't1', name: 'beach' }] });

		swapMode.leave();
		expect(sessionStorage.getItem(KEPT_AS)).toBeNull();
	});

	it('is never taken up by another account or a user who is not an admin', () => {
		const kept = JSON.stringify({
			user: 'admin-1',
			picks: [{ kind: 'person', id: 'p1', name: 'Ava Example' }]
		});
		sessionStorage.setItem(KEPT_AS, kept);
		swapMode.adopt('admin-2', true);
		expect(swapMode.on).toBe(false);
		expect(sessionStorage.getItem(KEPT_AS)).toBeNull();

		sessionStorage.setItem(KEPT_AS, kept);
		swapMode.adopt(null, false);
		swapMode.adopt('admin-1', false);
		expect(swapMode.on).toBe(false);
		expect(swapMode.picks).toEqual([]);
	});

	it("ends a guest's picking when that guest signs out, and writes none of it down", () => {
		swapMode.adopt('guest-1', false);
		swapMode.enter();
		swapMode.toggle({ kind: 'tag', id: 't1', name: 'beach' });
		swapMode.adopt('guest-1', false);
		expect(swapMode.picks).toHaveLength(1);
		expect(sessionStorage.getItem(KEPT_AS)).toBeNull();

		swapMode.adopt(null, false);
		expect(swapMode.on).toBe(false);
		expect(swapMode.picks).toEqual([]);
	});

	it('believes nothing in storage that is not a pick', () => {
		sessionStorage.setItem(
			KEPT_AS,
			JSON.stringify({
				user: 'admin-1',
				picks: [
					{ kind: 'filter', id: 'f1', name: 'Saved' },
					{ kind: 'person', id: 7, name: 'Ava Example' },
					{ kind: 'site', id: 's1', name: 'Harbor', extra: 'dropped' }
				]
			})
		);
		swapMode.adopt('admin-1', true);

		expect(swapMode.picks).toEqual([{ kind: 'site', id: 's1', name: 'Harbor' }]);
	});
});
