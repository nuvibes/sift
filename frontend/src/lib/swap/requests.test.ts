// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's Ask for a swap: offered to a guest who can ask, never to an admin (who starts one), and
 * its question says what happens in two sentences at most. Every state has its words.
 */

import { describe, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { fileVerbs, type FileVerbHandlers } from '$lib/grid/verbs';
import { wordsOf } from '$lib/components/common/toast-pieces';
import {
	declinedToast,
	everyWords,
	mineWords,
	myRequests,
	putBackToast,
	REQUEST_WORDS,
	type SwapRequestRow
} from './requests';

const NOTHING = () => {};
const PICK = {
	kind: 'tag' as const,
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed' as const
};
const HANDLERS: FileVerbHandlers = {
	tag: PICK,
	rename: NOTHING,
	collect: PICK,
	assign: PICK,
	site: PICK,
	photoSet: PICK,
	song: PICK,
	favorite: NOTHING,
	pin: NOTHING,
	rate: NOTHING,
	move: NOTHING,
	share: NOTHING,
	hide: NOTHING,
	save: NOTHING,
	link: NOTHING,
	autoEnrich: NOTHING,
	enrich: NOTHING,
	compress: NOTHING,
	edit: NOTHING,
	gif: NOTHING,
	remove: NOTHING
};
const SAVING = { label: () => 'Save', icon: () => 'download' as const };

function ids(isAdmin: boolean, handlers: FileVerbHandlers, allLocked = false): string[] {
	return fileVerbs(
		{ isAdmin, canSave: true, showingHidden: false, count: 2, allLocked, handlers },
		SAVING
	).map((verb) => verb.id);
}

describe('Ask for a swap', () => {
	it('is a guest act, offered only where the place can send one', () => {
		const asking: string[][] = [];
		const handlers = { ...HANDLERS, ask: (picked: string[]) => void asking.push(picked) };
		expect(ids(false, handlers)).toContain('ask');
		expect(ids(true, handlers)).not.toContain('ask');
		expect(ids(false, HANDLERS)).not.toContain('ask');
		expect(ids(false, handlers, true)).not.toContain('ask');
		const verb = fileVerbs(
			{ isAdmin: false, canSave: true, showingHidden: false, count: 2, handlers },
			SAVING
		).find((one) => one.id === 'ask');
		expect(verb?.label).toBe('Ask for a swap');
		verb?.run?.(['a', 'b']);
		expect(asking).toEqual([['a', 'b']]);
	});

	it('asks in two sentences at most, and counts the files', () => {
		expect(REQUEST_WORDS.askWhat.split(/(?<=\.)\s/)).toHaveLength(2);
		expect(REQUEST_WORDS.askTitle(1)).toBe('Ask for this file in a swap?');
		expect(REQUEST_WORDS.askTitle(1200)).toBe('Ask for 1,200 files in a swap?');
	});

	it('says every state, and a guest is never told a request was emptied', () => {
		for (const state of [
			'waiting',
			'expired',
			'withdrawn',
			'declined',
			'open',
			'moving',
			'done',
			'ended'
		] as const) {
			expect(mineWords(state)).toBeTruthy();
			expect(everyWords({ state })).toBeTruthy();
			/* Beside the file's name, "it" and "their" name nothing. */
			expect(`${mineWords(state)} ${everyWords({ state })}`).not.toMatch(/\b(it|their|them)\b/i);
		}
		expect(everyWords({ state: 'emptied' })).toContain('Nothing left to send');
		expect(Object.keys(REQUEST_WORDS).join(' ')).not.toMatch(/\bmy\b/i);
	});
});

describe('a declined request', () => {
	const row = (names: (string | null)[], total = names.length) =>
		({
			guest_name: 'sam',
			files: {
				items: names.map((name, at) => ({ id: `a${at}`, media_type: 'video', name, shared: true })),
				total
			}
		}) as SwapRequestRow;

	it('says who declined it to the guest and to an admin', () => {
		expect(mineWords('declined')).toBe('The admin declined this request');
		const declined = { state: 'declined' as const };
		expect(everyWords({ ...declined, declined_by: 'kim', declined_by_you: true })).toBe(
			'You declined this request'
		);
		expect(everyWords({ ...declined, declined_by: 'kim' })).toBe('kim declined this request');
		expect(everyWords(declined)).toBe('An admin declined this request');
	});

	it('is named in the toast by its guest and its files, each a way to them', () => {
		const said = declinedToast(row(['a.mp4']));
		expect(wordsOf(said)).toBe("Declined sam's request for a.mp4");
		expect(said.filter((one) => typeof one !== 'string')).toEqual([
			{ text: 'sam', kind: 'place', id: null, href: '/settings/users' },
			{ text: 'a.mp4', kind: 'asset', id: 'a0' }
		]);
		expect(wordsOf(declinedToast(row(['a.mp4', 'b.mp4'], 40)))).toBe(
			"Declined sam's request for a.mp4 and 39 more"
		);
		expect(wordsOf(declinedToast(row([null])))).toBe("Declined sam's request for a video");
		expect(wordsOf(declinedToast(row([])))).toBe("Declined sam's request for a swap");
		expect(wordsOf(putBackToast(row(['a.mp4'])))).toBe(
			"sam's request for a.mp4 is waiting for an answer again"
		);
	});
});

it('reads a long list again in as many answers as the server hands it over in', async () => {
	const get = vi.spyOn(api, 'get').mockImplementation(async (_path, options) => {
		const { limit, offset } = options?.query as { limit: number; offset: number };
		const length = Math.min(limit, 230 - offset);
		return { items: Array.from({ length }, (_u, at) => ({ id: `r${offset + at}` })), total: 230 };
	});

	expect((await myRequests()).items).toHaveLength(20);
	expect((await myRequests(225)).items).toHaveLength(225);
	expect((await myRequests(1000)).items).toHaveLength(230);
	expect(get).toHaveBeenCalledTimes(5);
	get.mockRestore();
});
