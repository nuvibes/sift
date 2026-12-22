// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's Ask for a swap: offered to a guest who can ask, never to an admin (who starts one), and
 * its question says what happens in two sentences at most. Every state has its words.
 */

import { describe, expect, it } from 'vitest';
import { fileVerbs, type FileVerbHandlers } from '$lib/grid/verbs';
import { everyWords, mineWords, REQUEST_WORDS } from './requests';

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
		expect(REQUEST_WORDS.askTitle(1)).toBe('Ask for 1 file in a swap?');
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
			expect(everyWords(state)).toBeTruthy();
		}
		expect(everyWords('emptied')).toContain('none of the files are shared');
		expect(Object.keys(REQUEST_WORDS).join(' ')).not.toMatch(/\bmy\b/i);
	});
});
