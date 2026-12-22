// SPDX-License-Identifier: AGPL-3.0-or-later
/* Change location from the plan to the change: the running check asked about on a timer, stopped,
 * the folders it refuses left out, and what a refusal says. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import * as client from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import {
	ChangeLocation,
	POLL_MS,
	type FolderCheck,
	type LocationCheck
} from './change-location.svelte';

const BASE = '/library/roots/change-location';

const check = (state: string, ...folders: [string, FolderCheck['verdict']][]): LocationCheck =>
	({
		id: 'check-1',
		state,
		folders: folders.map(([root_id, verdict]) => ({ root_id, verdict }))
	}) as unknown as LocationCheck;

function moving(...chosen: string[]): ChangeLocation {
	const store = new ChangeLocation();
	store.oldStart = 'D:\\media';
	store.newStart = 'E:\\media';
	store.chosen = chosen;
	return store;
}

let get: ReturnType<typeof vi.spyOn>;
let post: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	vi.useFakeTimers();
	get = vi.spyOn(client.api, 'get');
	post = vi.spyOn(client.api, 'post');
});

afterEach(() => {
	vi.clearAllTimers();
	vi.useRealTimers();
	vi.restoreAllMocks();
});

describe('the plan', () => {
	it('chooses every folder under the old place, each of which can be left out and put back', async () => {
		post.mockResolvedValue({ folders: [{ root_id: 'a' }, { root_id: 'b' }] } as never);
		const store = moving();
		store.goOn = true;

		await store.plan();

		expect(post).toHaveBeenCalledWith(`${BASE}/plan`, {
			body: { old_start: 'D:\\media', new_start: 'E:\\media' }
		});
		expect(store.chosen).toEqual(['a', 'b']);
		expect(store.goOn).toBe(false);
		store.toggle('a', false);
		expect(store.chosen).toEqual(['b']);
		store.toggle('a', true);
		store.toggle('a', true);
		expect(store.chosen).toEqual(['b', 'a']);
	});

	it("says a refusal in the server's words, or that Sift could not be reached", async () => {
		post.mockRejectedValueOnce(new client.ApiError(400, 'no', 'That folder is not there'));
		const store = moving();
		await store.plan();
		expect(store.refusal).toBe('That folder is not there');
		expect(store.busy).toBe(false);

		post.mockRejectedValueOnce(new TypeError('dropped'));
		await store.plan();
		expect(store.refusal).toBe(UNREACHABLE);
	});

	it('has no last change to undo where none can be read', async () => {
		get.mockRejectedValue(new Error('no'));
		const store = moving();
		await store.loadLast();
		await store.undo();
		expect(store.last).toBeNull();
		expect(post).not.toHaveBeenCalled();
	});
});

describe('the check', () => {
	it('is asked about until it is done, and leaves out what it refused', async () => {
		post.mockResolvedValue(check('running') as never);
		get
			.mockResolvedValueOnce(check('running') as never)
			.mockResolvedValueOnce(check('done', ['a', 'go'], ['b', 'refused']) as never);
		const store = moving('a', 'b');

		await store.startCheck();
		expect(post).toHaveBeenCalledWith(`${BASE}/check`, {
			body: { old_start: 'D:\\media', new_start: 'E:\\media', root_ids: ['a', 'b'] }
		});
		expect(store.ready).toBe(false);
		await vi.advanceTimersByTimeAsync(POLL_MS * 2);

		expect(get).toHaveBeenCalledTimes(2);
		expect(get).toHaveBeenCalledWith(`${BASE}/check/check-1`);
		expect(store.chosen).toEqual(['a']);
		expect(store.ready).toBe(true);
		await vi.advanceTimersByTimeAsync(POLL_MS * 5);
		expect(get).toHaveBeenCalledTimes(2);
	});

	it('stops and says so when it can no longer be asked about', async () => {
		post.mockResolvedValue(check('running') as never);
		get.mockRejectedValue(new TypeError('dropped'));
		const store = moving('a');
		await store.startCheck();

		await vi.advanceTimersByTimeAsync(POLL_MS * 4);

		expect(store.refusal).toBe(UNREACHABLE);
		expect(get).toHaveBeenCalledTimes(1);
	});

	it('is stopped on the server too, and shows how far it got', async () => {
		const del = vi.spyOn(client.api, 'del').mockResolvedValue(undefined as never);
		post.mockResolvedValue(check('running') as never);
		get.mockResolvedValue(check('cancelled') as never);
		const store = moving('a');
		await store.startCheck();

		await store.cancelCheck();

		expect(del).toHaveBeenCalledWith(`${BASE}/check/check-1`);
		expect(store.check?.state).toBe('cancelled');
		await vi.advanceTimersByTimeAsync(POLL_MS * 4);
		expect(get).toHaveBeenCalledTimes(1);

		del.mockRejectedValue(new Error('no'));
		await store.cancelCheck();
		expect(store.check).toBeNull();
		await store.cancelCheck();
		expect(del).toHaveBeenCalledTimes(2);
	});
});

describe('the change', () => {
	it('names the check it rests on and the folders chosen', async () => {
		const sent = vi
			.spyOn(client, 'request')
			.mockResolvedValue({ notes: ['One folder changed'] } as never);
		const store = moving('a');
		expect(await store.change()).toBeNull();

		store.check = check('done', ['a', 'some_missing']);
		store.goOn = true;

		expect(await store.change()).toEqual({ notes: ['One folder changed'] });
		expect(sent.mock.calls).toEqual([
			['POST', BASE, { body: { check_id: 'check-1', root_ids: ['a'], go_on: true } }]
		]);
	});

	it('answers nothing when it was refused, and says why', async () => {
		vi.spyOn(client, 'request').mockRejectedValue(new client.ApiError(409, 'no', 'Check it again'));
		const store = moving('a');
		store.check = check('done', ['a', 'go']);

		expect(await store.change()).toBeNull();
		expect(store.refusal).toBe('Check it again');
	});
});
