// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's Ask for a swap: offered to a guest who can ask, never to an admin (who starts one), and
 * its question says what happens in two sentences at most. Every state has its words.
 */

import { describe, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { fileVerbs, type FileVerbHandlers } from '$lib/grid/verbs';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { entityVerbs } from '$lib/components/entity/verbs';
import { askForThing } from './ask.svelte';
import {
	askVerb,
	declinedToast,
	everyWords,
	mineWords,
	myRequests,
	putBackToast,
	REQUEST_WORDS,
	THING_WORDS,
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

describe('Ask for a Swap', () => {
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
		expect(verb?.label).toBe('Ask for a Swap');
		verb?.run?.(['a', 'b']);
		expect(asking).toEqual([['a', 'b']]);
	});

	it('asks in two sentences at most, and counts the files', () => {
		for (const said of [REQUEST_WORDS.askWhat(1, 'walk'), REQUEST_WORDS.askWhat(1200)]) {
			expect(said.split(/(?<=\.)\s/)).toHaveLength(2);
		}
		expect(REQUEST_WORDS.askWhat(1)).toContain('to send the file you chose to your own Sift.');
		expect(REQUEST_WORDS.askWhat(1200)).toContain('to send these 1,200 files to your own Sift.');
		expect(REQUEST_WORDS.askTitle(1)).toBe('Ask for the file you chose in a Swap?');
		expect(REQUEST_WORDS.askTitle(1, 'harbor-walk.mp4')).toBe(
			'Ask for the file "harbor-walk.mp4" in a Swap?'
		);
		expect(REQUEST_WORDS.askTitle(1200, 'harbor-walk.mp4')).toBe('Ask for 1,200 files in a Swap?');
	});

	it('says every state, and never that a request with nothing left was declined', () => {
		for (const state of [
			'waiting',
			'expired',
			'withdrawn',
			'declined',
			'emptied',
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
		expect(everyWords({ state: 'emptied' })).toContain(
			"The requested items aren't shared with the guest anymore, so there's nothing to send"
		);
		expect(mineWords('emptied')).not.toMatch(/declined/);
		expect(REQUEST_WORDS.noLongerShared(2, 2, 'sam')).toBe(
			'None of the items sam asked for are shared with sam anymore'
		);
		expect(REQUEST_WORDS.noLongerShared(2, 3, 'sam', true)).toBe(
			"2 of these items aren't shared with sam anymore"
		);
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
		expect(wordsOf(declinedToast(row([])))).toBe("Declined sam's request for a Swap");
		expect(wordsOf(putBackToast(row(['a.mp4'])))).toBe(
			"sam's request for a.mp4 is waiting for an answer again"
		);
	});

	it('is named by the thing asked for, with its kind and a way to it, and the rest counted', () => {
		const things = (total: number) =>
			({
				guest_name: 'sam',
				files: {
					items: [
						{ id: 'p1', kind: 'person', media_type: null, name: 'Ava Example', shared: true },
						{ id: 'a1', kind: 'asset', media_type: 'video', name: 'a.mp4', shared: true }
					].slice(0, Math.min(total, 2)),
					total
				}
			}) as SwapRequestRow;
		const one = declinedToast(things(1));
		expect(wordsOf(one)).toBe("Declined sam's request for the Person Ava Example");
		expect(one.at(-1)).toEqual({ text: 'Ava Example', kind: 'person', id: 'p1' });
		expect(wordsOf(declinedToast(things(4)))).toBe(
			"Declined sam's request for the Person Ava Example and 3 more things"
		);
		expect(wordsOf(putBackToast(things(2)))).toBe(
			"sam's request for the Person Ava Example and 1 more thing is waiting for an answer again"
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

	get.mockClear();
	const found = await myRequests(0, 'r210');
	expect(found.items.some((one) => one.id === 'r210')).toBe(true);
	expect(get.mock.calls.length).toBeLessThan(5);
	expect((await myRequests(0, 'gone')).items).toHaveLength(230);
	get.mockRestore();
});

describe('Ask for a Swap on a thing', () => {
	it('is one row for every kind of thing: a guest with a handler, never an admin', () => {
		const asked: string[][] = [];
		const handlers = { ask: (ids: string[]) => void asked.push(ids) };
		const guest = entityVerbs({ isAdmin: false, handlers }).find((verb) => verb.id === 'ask');
		expect(guest).toEqual({ ...askVerb(handlers.ask), run: guest?.run });
		guest?.run?.(['p1']);
		expect(asked).toEqual([['p1']]);
		expect(entityVerbs({ isAdmin: true, handlers }).map((verb) => verb.id)).not.toContain('ask');
		expect(entityVerbs({ isAdmin: false, handlers: {} }).map((verb) => verb.id)).toEqual([]);
		expect(askForThing(true, 'person', { id: 'p1', name: 'Ava Example' })).toEqual([]);
		expect(askForThing(false, 'person', null)).toEqual([]);
		expect(askForThing(false, 'tag', { id: 't1', name: 'poolside' })[0].label).toBe(
			'Ask for a Swap'
		);
	});

	it('names one thing by its kind and counts several, in two sentences at most', () => {
		expect(REQUEST_WORDS.askThingsTitle('person', ['Ava Example'])).toBe(
			'Ask for the Person "Ava Example" in a Swap?'
		);
		expect(REQUEST_WORDS.askThingsTitle('photo_set', ['a', 'b'])).toBe(
			'Ask for 2 Photo Sets in a Swap?'
		);
		for (const kind of Object.keys(THING_WORDS) as (keyof typeof THING_WORDS)[]) {
			for (const names of [['poolside'], ['a', 'b', 'c']]) {
				const said = REQUEST_WORDS.askThingsWhat(kind, names);
				expect(said.split(/(?<=\.)\s/)).toHaveLength(2);
				expect(said).toContain(
					names.length === 1 ? `the ${THING_WORDS[kind][0]} "poolside"` : `these 3 `
				);
				expect(said).toContain('when the request is approved');
				expect(said).not.toMatch(/\b(it|them|they|their)\b/i);
			}
		}
		expect(REQUEST_WORDS.the({ kind: 'site', media_type: null })).toBe('the Site');
		expect(REQUEST_WORDS.unnamed({ kind: 'song', media_type: null })).toBe('a Song');
		expect(REQUEST_WORDS.the({ media_type: 'image' })).toBe('the photo');
		expect(REQUEST_WORDS.andMore(1)).toBe('and 1 more file');
		expect(REQUEST_WORDS.andMore(2, true)).toBe('and 2 more things');
		expect(REQUEST_WORDS.holds(1, null)).toBe('1 file shared with you now');
		expect(REQUEST_WORDS.leftOut('1', 1)).toBe(
			"1 of the things you chose wasn't included, because it's already in another request."
		);
	});
});
