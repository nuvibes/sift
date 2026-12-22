// SPDX-License-Identifier: AGPL-3.0-or-later
/* Closing Change location, or finding the folders again, while an answer is on its way: the old
 * new place's plan, check and refusal never come back, and Change is never lit for it. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { ChangeLocation, POLL_MS } from './change-location.svelte';

const RUNNING = { id: 'old', state: 'running', folders: [] };
const DONE = { id: 'old', state: 'done', folders: [{ root_id: 'a', verdict: 'go' }] };

type Land = (answer: unknown) => void;

let landing: Record<string, Land>;

/* Every request waits for the test, by its verb and the last part of its address. */
function waiting(verb: 'get' | 'post' | 'del'): void {
	vi.spyOn(api, verb).mockImplementation(((path: string) => {
		const which = `${verb} ${path.split('/').at(-1)}`;
		return new Promise((land: Land) => (landing[which] = land));
	}) as never);
}

beforeEach(() => {
	vi.useFakeTimers();
	landing = {};
	for (const verb of ['get', 'post', 'del'] as const) waiting(verb);
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
});

const settle = () => vi.advanceTimersByTimeAsync(1);

async function checking(): Promise<ChangeLocation> {
	const store = new ChangeLocation();
	store.oldStart = 'D:\\';
	store.newStart = 'E:\\';
	store.chosen = ['a'];
	void store.startCheck();
	landing['post check'](RUNNING);
	await settle();
	expect(store.check?.state).toBe('running');
	return store;
}

it('drops the answer about a running check once the folders are found again', async () => {
	const store = await checking();
	await vi.advanceTimersByTimeAsync(POLL_MS);
	store.newStart = 'F:\\';
	void store.plan();
	landing['post plan']({ folders: [{ root_id: 'a' }] });
	await settle();

	landing['get old'](DONE);
	await settle();
	expect([store.check, store.ready]).toEqual([null, false]);
});

it('drops a check that had only just been asked for, and asks nothing more about it', async () => {
	const store = new ChangeLocation();
	void store.startCheck();
	store.stop();
	expect(store.busy).toBe(false);
	landing['post check'](RUNNING);
	await vi.advanceTimersByTimeAsync(POLL_MS * 2);
	expect(store.check).toBeNull();
	expect(api.get).not.toHaveBeenCalled();
});

it('drops the folders of a place no longer asked about, and keeps the later ask busy', async () => {
	const store = new ChangeLocation();
	void store.plan();
	const first = landing['post plan'];
	void store.plan();
	first({ folders: [{ root_id: 'z' }] });
	await settle();
	expect([store.planned, store.busy]).toEqual([null, true]);
	landing['post plan']({ folders: [{ root_id: 'a' }] });
	await settle();
	expect([store.chosen, store.busy]).toEqual([['a'], false]);
});

it('does not put a canceled check back over a new plan', async () => {
	const store = await checking();
	void store.cancelCheck();
	landing['del old']({});
	await settle();
	void store.plan();
	landing['get old']({ ...DONE, state: 'canceled' });
	await settle();
	expect(store.check).toBeNull();
});
