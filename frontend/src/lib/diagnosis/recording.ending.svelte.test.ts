// SPDX-License-Identifier: AGPL-3.0-or-later
/* The end of a recording: the way to the server timed, this browser's half sent with it, the
 * window closing by itself, and what is said when a request fails. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const held = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), fetch: vi.fn() }));

vi.mock('$lib/api/client', () => ({
	API_PREFIX: '/api',
	api: { get: held.get, post: held.post },
	fetchInSession: held.fetch
}));

import type { Collector } from './collector';
import { probe, recorder } from './recording.svelte';

const HALF = { requests: [], long_tasks: [], frames: {}, videos: [] };
const collector = () => {
	const fake = { start: vi.fn(), stop: vi.fn(() => HALF) };
	return { fake, as: fake as unknown as Collector };
};

const answered = (bytes = 0) => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(bytes) });

beforeEach(() => {
	vi.useFakeTimers();
	sessionStorage.clear();
	recorder.state = null;
	recorder.shown = null;
	recorder.failed = false;
	recorder.unread = false;
	recorder.mine = null;
	held.fetch.mockResolvedValue(answered(2_000_000));
	held.get.mockResolvedValue({ running: { id: 'rec1' }, kept: [] });
	held.post.mockImplementation(async (path: string) =>
		path === '/diagnosis/start'
			? { id: 'rec1', most_seconds: 300, routes: ['/assets'] }
			: { id: 'rec1', findings: [] }
	);
});

afterEach(() => {
	recorder.forget();
	vi.clearAllTimers();
	vi.useRealTimers();
	vi.clearAllMocks();
});

describe('the way to the server', () => {
	it('is three small answers and the pace of one download', async () => {
		let at = 0;
		const clock = () => (at += 500);
		expect(await probe(clock)).toEqual({ latency_ms: [500, 500, 500], megabytes_per_second: 4 });
		expect(held.fetch.mock.calls.map(([path]) => path)).toEqual([
			'/api/diagnosis/probe',
			'/api/diagnosis/probe',
			'/api/diagnosis/probe',
			'/api/diagnosis/probe/download'
		]);
	});

	it('is as much as could be measured where a request fails', async () => {
		held.fetch.mockResolvedValueOnce(answered()).mockResolvedValueOnce({ ok: false });
		expect((await probe()).latency_ms).toHaveLength(1);
		held.fetch.mockResolvedValueOnce(answered()).mockRejectedValueOnce(new TypeError('dropped'));
		expect((await probe()).latency_ms).toHaveLength(1);
		held.fetch.mockRejectedValue(new TypeError('dropped'));
		expect(await probe()).toEqual({ latency_ms: [] });
		held.fetch.mockReset();
		for (let n = 0; n < 3; n += 1) held.fetch.mockResolvedValueOnce(answered());
		held.fetch.mockResolvedValueOnce({ ok: false });
		expect(await probe()).not.toHaveProperty('megabytes_per_second');
	});
});

describe('Stop', () => {
	it("sends this browser's half with it, and draws the verdict", async () => {
		const one = collector();
		await recorder.start(one.as);
		expect(recorder.running).toBe(true);

		await recorder.stop();

		expect(one.fake.stop).toHaveBeenCalledTimes(1);
		expect(held.post).toHaveBeenLastCalledWith('/diagnosis/rec1/stop', {
			body: { browser: expect.objectContaining({ ...HALF, probe: expect.anything() }) }
		});
		expect(recorder.shown?.id).toBe('rec1');
		expect(recorder.mine).toBeNull();
		expect(recorder.busy).toBe(false);
	});

	it('is pressed for it when the window closes by itself', async () => {
		await recorder.start(collector().as);
		await vi.advanceTimersByTimeAsync(299_000);
		expect(held.post).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(1000);
		expect(held.post.mock.calls[1][0]).toBe('/diagnosis/rec1/stop');
	});

	it('stops one another browser started without a half of its own', async () => {
		await recorder.load();
		await recorder.stop();
		expect(held.post).toHaveBeenCalledWith('/diagnosis/rec1/stop', { body: { browser: null } });
		expect(held.fetch).not.toHaveBeenCalled();
	});

	it('does nothing where nothing is running', async () => {
		await recorder.stop();
		expect(held.post).not.toHaveBeenCalled();
	});
});

describe('a request that fails', () => {
	it('is said, and leaves the button usable', async () => {
		held.post.mockRejectedValue(new Error('no'));
		const one = collector();
		await recorder.start(one.as);
		expect(recorder.failed).toBe(true);
		expect(recorder.busy).toBe(false);
		expect(one.fake.start).not.toHaveBeenCalled();
	});

	it('stays said after a Stop that failed, through the read that follows it', async () => {
		await recorder.start(collector().as);
		held.post.mockRejectedValueOnce(new Error('no'));
		await recorder.stop();
		expect(recorder.failed).toBe(true);
		expect(recorder.unread).toBe(false);
		await recorder.stop();
		expect(recorder.failed).toBe(false);
	});

	it('is said when one kept cannot be opened, and cleared by a read that works', async () => {
		held.get.mockRejectedValueOnce(new Error('no'));
		await recorder.open('old1');
		expect(recorder.unread).toBe(true);
		expect(recorder.failed).toBe(false);
		await recorder.load();
		expect(recorder.unread).toBe(false);

		held.get.mockResolvedValueOnce({ id: 'old1' });
		await recorder.open('old1');
		expect(recorder.shown?.id).toBe('old1');
	});
});
