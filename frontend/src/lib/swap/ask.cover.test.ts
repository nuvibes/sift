// SPDX-License-Identifier: AGPL-3.0-or-later
/* The question a guest is asked before a request goes, what is sent, and what is said after. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { goto } from '$app/navigation';
import { api, ApiError } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { toasts } from '$lib/shell/toasts.svelte';
import { askForThing, swapAsk } from './ask.svelte';

const post = vi.spyOn(api, 'post');
const show = vi.spyOn(toasts, 'show');

const TAG = { kind: 'tag' as const, id: 't1', name: 'beach' };

const file = (id: string, name: string | null = `${id}.mp4`) => ({
	id,
	kind: 'asset',
	media_type: 'video',
	name,
	art: null,
	shared: true
});

/** A request as the server answers it: what it asks for, and how much of it waits already. */
const sent = (items: object[], waiting = 0, total = items.length) => ({
	id: 'r1',
	state: 'waiting',
	files: { items, total },
	already_waiting: waiting
});

/** What the one toast reads, and what its button does. */
const said = () => wordsOf(show.mock.calls[0][0]);
const follow = () => show.mock.calls[0][1]?.action?.run?.();

beforeEach(() => {
	post.mockReset().mockResolvedValue(sent([file('a1')]));
	show.mockReset().mockReturnValue(0);
	vi.mocked(goto).mockClear();
});

afterEach(() => {
	swapAsk.open = false;
	swapAsk.asking = { files: [], names: [], things: [] };
});

describe('the question', () => {
	it('is not opened over nothing', () => {
		swapAsk.files([], () => null);
		swapAsk.things([]);
		expect(swapAsk.open).toBe(false);
	});

	it('names the one thing asked for by its kind, there and in what will be sent', () => {
		const [verb] = askForThing(false, 'person', { id: 'p1', name: 'Bryn Calloway' });
		expect(swapAsk.open).toBe(false);
		verb.run?.([]);
		expect(swapAsk.open).toBe(true);
		expect(swapAsk.title).toBe('Ask for the Person "Bryn Calloway" in a Swap?');
		expect(swapAsk.consequence).toMatch(
			/^Ask an admin to send every file of the Person "Bryn Calloway" that's shared with you, as the Person is when the request is approved/
		);
	});

	it('counts several things of one kind', () => {
		swapAsk.things([TAG, { ...TAG, id: 't2', name: 'dusk' }]);
		expect(swapAsk.title).toBe('Ask for 2 Tags in a Swap?');
		expect(swapAsk.consequence).toContain(
			"Ask an admin to send every file of these 2 Tags that's shared with you, as the Tags are when the request is approved"
		);
	});

	it('is about the files themselves where files are asked for, in place of what was before', () => {
		swapAsk.things([TAG]);
		swapAsk.files(['a1'], () => 'wrenfield_1.mp4');
		expect(swapAsk.title).toBe('Ask for the file "wrenfield_1.mp4" in a Swap?');
		expect(swapAsk.consequence).toMatch(
			/^Ask an admin to send the file "wrenfield_1\.mp4" to your own Sift\./
		);
	});

	it('counts several files, and calls one with no name to show the file that was chosen', () => {
		swapAsk.files(['a1', 'a2', 'a3'], (id) => `${id}.mp4`);
		expect(swapAsk.title).toBe('Ask for 3 files in a Swap?');
		expect(swapAsk.consequence).toMatch(/^Ask an admin to send these 3 files to your own Sift\./);

		swapAsk.files(['a1'], () => null);
		expect(swapAsk.title).toBe('Ask for the file you chose in a Swap?');
		expect(swapAsk.consequence).toMatch(
			/^Ask an admin to send the file you chose to your own Sift\./
		);
	});

	it('says everything picked at once: files, one kind, or several', () => {
		const clip = { kind: 'asset' as const, id: 'a1', name: 'harbor-walk.mp4' };
		swapAsk.picks([]);
		expect(swapAsk.open).toBe(false);

		swapAsk.picks([clip]);
		expect(swapAsk.title).toBe('Ask for the file "harbor-walk.mp4" in a Swap?');
		swapAsk.picks([TAG]);
		expect(swapAsk.title).toBe('Ask for the Tag "beach" in a Swap?');
		swapAsk.picks([TAG, { kind: 'person', id: 'p1', name: 'Bryn Calloway' }]);
		expect(swapAsk.title).toBe('Ask for 2 things in a Swap?');

		swapAsk.picks([clip, TAG]);
		expect(swapAsk.title).toBe('Ask for 2 things in a Swap?');
		expect(swapAsk.consequence).toContain(
			'Ask an admin to send the files you chose to your own Sift, along with shared files from anything else you chose'
		);
		expect(swapAsk.asking.names).toEqual(['harbor-walk.mp4', 'beach']);
	});

	it('is offered to no admin, and over nothing not known yet', () => {
		expect(askForThing(true, 'tag', TAG)).toEqual([]);
		expect(askForThing(false, 'tag', null)).toEqual([]);
	});
});

describe('sending the request', () => {
	it('sends the things by kind and id alone, and lets the picks go', async () => {
		const done = vi.fn();
		swapAsk.things([TAG], done);

		await swapAsk.send();

		expect(post).toHaveBeenCalledExactlyOnceWith('/swap/requests', {
			body: { asset_ids: [], things: [{ kind: 'tag', id: 't1' }] }
		});
		expect(done).toHaveBeenCalledTimes(1);
	});

	it('names what the request asks for, with the way to that one request', async () => {
		post.mockResolvedValue(sent([{ ...file('t1', 'beach'), kind: 'tag' }]));
		swapAsk.things([TAG]);

		await swapAsk.send();

		expect(said()).toBe('Request sent for the Tag beach');
		expect(show.mock.calls[0][1]?.action?.label).toBe('Show requests');
		expect(goto).not.toHaveBeenCalled();
		follow();
		expect(goto).toHaveBeenCalledExactlyOnceWith('/swap#request-r1');
	});

	it('sends files and things picked together in one request', async () => {
		const done = vi.fn();
		swapAsk.picks([{ kind: 'asset', id: 'a1', name: 'harbor-walk.mp4' }, TAG], done);
		await swapAsk.send();
		expect(post).toHaveBeenCalledExactlyOnceWith('/swap/requests', {
			body: { asset_ids: ['a1'], things: [{ kind: 'tag', id: 't1' }] }
		});
		expect(done).toHaveBeenCalledTimes(1);
	});

	it('sends the files by id', async () => {
		swapAsk.files(['a1', 'a2'], () => null);
		await swapAsk.send();
		expect(post).toHaveBeenCalledExactlyOnceWith('/swap/requests', {
			body: { asset_ids: ['a1', 'a2'], things: [] }
		});
	});

	it.each([
		[1, ". 1 of the things you chose wasn't included, because it's"],
		[2, ". 2 of the things you chose weren't included, because they're"]
	])('says when %i of them already waited, after what was asked for', async (waiting, left) => {
		post.mockResolvedValue(sent([file('a1'), file('a2')], waiting));
		swapAsk.files(['a1', 'a2', 'a3', 'a4'], () => null);

		await swapAsk.send();

		expect(said()).toBe(`Request sent for a1.mp4 and a2.mp4${left} already in another request.`);
	});

	for (const [failure, words] of [
		[new ApiError(409, 'refused', 'You have too many requests.'), 'You have too many requests.'],
		[new ApiError(500, 'The server failed.'), 'The server failed.'],
		[new Error('down'), "Sift couldn't send the request"]
	] as const) {
		it(`says "${words}" and keeps the picks when it is refused`, async () => {
			post.mockRejectedValue(failure);
			const done = vi.fn();
			swapAsk.files(['a1'], () => null, done);
			await swapAsk.send();
			expect(show).toHaveBeenCalledExactlyOnceWith(words, {
				tone: 'error',
				failure: expect.anything()
			});
			expect(done).not.toHaveBeenCalled();
		});
	}
});
