// SPDX-License-Identifier: AGPL-3.0-or-later
/* A recording's list that cannot be read, and a mark in the tab's storage that is not one. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({
	API_PREFIX: '/api',
	api: { get, post: vi.fn() },
	fetchInSession: vi.fn()
}));

import type { Collector } from './collector';
import { recorder } from './recording.svelte';

beforeEach(() => {
	get.mockReset();
});
afterEach(() => sessionStorage.clear());

it('says the recordings could not be read until they can be, and keeps what it had', async () => {
	const held = { running: null, kept: [] };
	get.mockResolvedValueOnce(held).mockRejectedValueOnce(new Error('no')).mockResolvedValue(held);
	await recorder.load();
	expect(recorder.unread).toBe(false);
	await recorder.load();
	expect(recorder.unread).toBe(true);
	expect(recorder.state).toEqual(held);
	await recorder.load();
	expect(recorder.unread).toBe(false);
});

it.each(['{not kept', '{"id":7,"routes":[]}', '{"id":"rec1"}'])(
	'goes on with nothing after a reload that finds %s',
	async (found) => {
		sessionStorage.setItem('sift.recording', found);
		const start = vi.fn();
		await recorder.resume({ start } as unknown as Collector);
		expect(start).not.toHaveBeenCalled();
		expect(get).not.toHaveBeenCalled();
		expect(recorder.mine).toBeNull();
	}
);
