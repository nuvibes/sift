/* The rail in one window while it is arranged in another. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { settingChanges } from '$lib/library/changes.svelte';
import { DEFAULT_RAIL_ORDER } from './nav';
import { rail } from './rail-state.svelte';

const ORDER = 'sift.rail.order';
const HIDDEN = 'sift.rail.hidden';

const get = vi.spyOn(api, 'get');
const put = vi.spyOn(api, 'put');

/** The shipped rail with People first. */
const PEOPLE_FIRST = ['people', 'browse', ...DEFAULT_RAIL_ORDER.slice(2)];

let account: Record<string, string> = {};

beforeEach(async () => {
	localStorage.clear();
	account = {};
	get.mockReset().mockImplementation(async () => ({ state: account }));
	put.mockReset().mockResolvedValue(undefined);
	await rail.hydrate('u1');
	get.mockClear();
});

afterEach(() => {
	rail.release();
	localStorage.clear();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
}

/** An answer held back until the test lets it go. */
function held<T>(): { promise: Promise<T>; answer: (value: T) => void } {
	let answer: (value: T) => void = () => {};
	const promise = new Promise<T>((resolve) => (answer = resolve));
	return { promise, answer };
}

describe('an arrangement made in another window', () => {
	it('is taken up here when a setting is announced, and kept for the next load', async () => {
		account = { 'rail.order': PEOPLE_FIRST.join(','), 'rail.hidden': 'tags,settings' };
		settingChanges.changed();
		await vi.waitFor(() => expect(rail.order).toEqual(PEOPLE_FIRST));

		expect(rail.shows('tags')).toBe(false);
		expect(rail.shows('settings'), 'the way back was put away').toBe(true);
		expect(localStorage.getItem(ORDER)).toBe(PEOPLE_FIRST.join(','));
		expect(localStorage.getItem(HIDDEN)).toBe('tags,settings');
		expect(put, 'it was sent back where it came from').not.toHaveBeenCalled();
	});

	it('puts the rail back as shipped when it was reset there', async () => {
		rail.hide('tags');
		await settle();
		await rail.follow();
		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.hidden).toEqual([]);
		expect(localStorage.getItem(HIDDEN)).toBeNull();
	});

	it('is not asked for before the account has answered', async () => {
		rail.release();
		await rail.follow();
		expect(get).not.toHaveBeenCalled();
	});

	it('is not asked for while a change made here is still being saved', async () => {
		const saving = held<undefined>();
		put.mockReturnValue(saving.promise);
		rail.hide('tags');
		await rail.follow();
		expect(get).not.toHaveBeenCalled();
		expect(rail.shows('tags')).toBe(false);

		saving.answer(undefined);
		await settle();
		await rail.follow();
		expect(get).toHaveBeenCalledTimes(1);
	});

	it('gives way to a change made here while the answer was on its way', async () => {
		const asked = held<{ state: Record<string, string> }>();
		get.mockReturnValue(asked.promise);
		const following = rail.follow();
		const saving = held<undefined>();
		put.mockReturnValue(saving.promise);
		rail.hide('tags');
		asked.answer({ state: { 'rail.order': PEOPLE_FIRST.join(',') } });
		await following;
		saving.answer(undefined);
		await settle();

		expect(rail.shows('tags')).toBe(false);
		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
	});

	it('changes nothing drawn when the account cannot be read, and is asked for again', async () => {
		rail.hide('tags');
		await settle();
		get.mockRejectedValueOnce(new Error('no answer'));
		await rail.follow();
		expect(rail.shows('tags')).toBe(false);
		expect(localStorage.getItem(HIDDEN)).toBe('tags');

		account = { 'rail.hidden': 'songs' };
		await rail.follow();
		expect(rail.hidden).toEqual(['songs']);
	});
});

describe('a row put down where it already was', () => {
	it.each([
		['beside its neighbour', () => rail.placeBy('people', 'browse', 'after')],
		['at the end of its half', () => rail.placeInRegion('theater', 'above')]
	])('%s sends nothing and writes nothing', (_, putDown) => {
		putDown();
		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(put).not.toHaveBeenCalled();
		expect(localStorage.getItem(ORDER)).toBeNull();
	});

	it('is sent where it does move', () => {
		rail.placeBy('people', 'browse', 'before');
		expect(rail.order).toEqual(PEOPLE_FIRST);
		expect(put).toHaveBeenCalledExactlyOnceWith('/settings/interface', {
			body: { state: { 'rail.order': PEOPLE_FIRST.join(','), 'rail.hidden': null } }
		});
	});
});
