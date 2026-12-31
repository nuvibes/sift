/* The one thing in here that is a GUARD rather than an arrangement.
 *
 * Most of what this module remembers is a band being open or a list being sorted: forgetting it
 * costs somebody a click. The delete confirmation is not that: switching it off removes a question
 * asked before files leave a disk, so the three calls have to behave exactly as they say. In
 * particular the way BACK has to work, because a guard somebody can switch off and cannot switch on
 * is a guard they lose by accident.
 */

import { beforeEach, describe, expect, it } from 'vitest';

import {
	deleteConfirmationSkipped,
	forgetDeleteConfirmation,
	rememberDeleteConfirmation
} from './remembered.svelte';

beforeEach(() => {
	forgetDeleteConfirmation();
});

describe('the second delete question', () => {
	it('is asked until somebody says otherwise', () => {
		expect(deleteConfirmationSkipped()).toBe(false);
	});

	it('is skipped once, and only once, it has been agreed to', () => {
		rememberDeleteConfirmation();
		expect(deleteConfirmationSkipped()).toBe(true);
	});

	it('comes back, and leaves nothing behind in this browser', () => {
		rememberDeleteConfirmation();

		forgetDeleteConfirmation();

		expect(deleteConfirmationSkipped()).toBe(false);
		// Cleared rather than written as a "no". The difference is whether this browser has an
		// opinion at all: a stored "no" would outrank a later change to what Sift asks by default,
		// which is the one thing a default is for.
		expect(localStorage.getItem('sift.delete.noConfirm')).toBeNull();
	});
});

describe("how many rows a list had, for its placeholder's room", () => {
	it('gives the fallback where this browser has never read the list', async () => {
		localStorage.clear();
		const { rememberedRows } = await import('./remembered.svelte');
		expect(rememberedRows('some.list', 4)).toBe(4);
	});

	it('gives back what was read last, none where there were none, no more than a screen holds', async () => {
		localStorage.clear();
		const { rememberRows, rememberedRows } = await import('./remembered.svelte');
		rememberRows('some.list', 7);
		expect(localStorage.getItem('sift.rows.some.list')).toBe('7');
		expect(rememberedRows('some.list', 4)).toBe(7);

		rememberRows('some.list', 0);
		expect(rememberedRows('some.list', 4)).toBe(0);
		rememberRows('some.list', 400);
		expect(rememberedRows('some.list', 4)).toBe(12);
	});

	it('gives the fallback for a value that is no count', async () => {
		localStorage.setItem('sift.rows.some.list', 'many');
		const { rememberedRows } = await import('./remembered.svelte');
		expect(rememberedRows('some.list', 4)).toBe(4);
	});
});

describe('how tall something stood, for the room its placeholder keeps', () => {
	it('gives nothing where this browser has never drawn it', async () => {
		localStorage.clear();
		const { rememberedRoom } = await import('./remembered.svelte');
		expect(rememberedRoom('some.wall')).toBeNull();
	});

	it('gives back the heights kept, with the width they were taken at beside them', async () => {
		localStorage.clear();
		const { rememberRoom, rememberedRoom } = await import('./remembered.svelte');
		rememberRoom('some.wall', 636.4);
		expect(localStorage.getItem('sift.room.some.wall')).toBe(`636,${window.innerWidth}`);
		expect(rememberedRoom('some.wall')).toEqual([636]);

		rememberRoom('some.head', 88, 61);
		expect(rememberedRoom('some.head', 2)).toEqual([88, 61]);
		// Asked for as another number of parts, it is not this thing's hint.
		expect(rememberedRoom('some.head')).toBeNull();
	});

	it('does not use a height taken at another width, or one that is no number', async () => {
		const { rememberedRoom } = await import('./remembered.svelte');
		localStorage.setItem('sift.room.some.wall', `636,${window.innerWidth + 400}`);
		expect(rememberedRoom('some.wall')).toBeNull();
		localStorage.setItem('sift.room.some.wall', `tall,${window.innerWidth}`);
		expect(rememberedRoom('some.wall')).toBeNull();
	});

	it('holds no more than a screen and a half', async () => {
		const { rememberedRoom } = await import('./remembered.svelte');
		localStorage.setItem('sift.room.some.wall', `90000,${window.innerWidth}`);
		expect(rememberedRoom('some.wall')).toEqual([1200]);
	});
});
