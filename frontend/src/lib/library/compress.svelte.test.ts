// SPDX-License-Identifier: AGPL-3.0-or-later
/* Compressing: what is asked of the server, waiting for a sample, and a size in words. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import * as client from '$lib/api/client';
import {
	preflight,
	sample,
	sampleUrl,
	start,
	waitForSample,
	wholeCopy,
	type CompressRequest
} from '$lib/library/compress.svelte';

const REQUEST = { asset_ids: ['f1'], preset: 'small' } as unknown as CompressRequest;

beforeEach(() => {
	vi.spyOn(client.api, 'post').mockResolvedValue({ job_id: 'j1' } as never);
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
});

describe('what is asked', () => {
	it('asks first, then does it, with the same request', async () => {
		await preflight(REQUEST);
		await start(REQUEST);
		await sample('a/1', REQUEST);

		expect(vi.mocked(client.api.post).mock.calls).toEqual([
			['/compress/preflight', { body: REQUEST }],
			['/compress', { body: REQUEST }],
			['/assets/a%2F1/compress/sample', { body: REQUEST }]
		]);
		expect(sampleUrl('j/1')).toBe('/api/compress/samples/j%2F1');
	});
});

describe('more files than one request names', () => {
	const many = { ...REQUEST, asset_ids: Array.from({ length: 700 }, (_, at) => `f${at}`) };
	const sizes = () =>
		vi
			.mocked(client.api.post)
			.mock.calls.map(([, asked]) => (asked!.body as CompressRequest).asset_ids.length);

	it('are asked about five hundred at a time, and the answers are one', async () => {
		const answer = (files: number, suggested: number | null) => ({
			target_bytes: 1000,
			files: Array.from({ length: files }, () => ({})),
			eligible_count: files,
			unreachable_count: 1,
			copy_only_count: 2,
			audio_conversion_count: 3,
			suggested_target_bytes: suggested
		});
		vi.mocked(client.api.post)
			.mockResolvedValueOnce(answer(500, 4000) as never)
			.mockResolvedValueOnce(answer(200, 9000) as never);

		const said = await preflight(many);

		expect(sizes()).toEqual([500, 200]);
		expect(said.files).toHaveLength(700);
		expect(said).toMatchObject({
			target_bytes: 1000,
			eligible_count: 700,
			unreachable_count: 2,
			copy_only_count: 4,
			audio_conversion_count: 6,
			suggested_target_bytes: 9000
		});
	});

	it('are started five hundred at a time, and the ones refused after the first are counted', async () => {
		const failure = new Error('no');
		vi.mocked(client.api.post)
			.mockResolvedValueOnce({ started: 490, skipped: 10 } as never)
			.mockResolvedValueOnce({ started: 200, skipped: 0 } as never)
			.mockResolvedValueOnce({ started: 490, skipped: 10 } as never)
			.mockRejectedValue(failure);

		expect(await start(many)).toEqual({ started: 690, skipped: 10, unsent: 0 });
		expect(sizes()).toEqual([500, 200]);
		expect(await start(many)).toEqual({ started: 490, skipped: 10, unsent: 200, failure });
		await expect(start(many)).rejects.toBe(failure);
	});
});

describe('waiting for the sample', () => {
	it('keeps asking through a not-yet and a dropped request, one byte at a time', async () => {
		vi.useFakeTimers();
		const asked = vi
			.spyOn(client, 'fetchInSession')
			.mockResolvedValueOnce(new Response(null, { status: 404 }))
			.mockRejectedValueOnce(new TypeError('dropped'))
			.mockResolvedValueOnce(
				new Response('x', { status: 206, headers: { 'Content-Range': 'bytes 0-0/6000000' } })
			);

		const waiting = waitForSample('j1');
		await vi.advanceTimersByTimeAsync(2000);

		await expect(waiting).resolves.toBe(6_000_000);
		expect(asked).toHaveBeenCalledTimes(3);
		expect(asked).toHaveBeenLastCalledWith('/api/compress/samples/j1', {
			method: 'GET',
			headers: { Range: 'bytes=0-0' }
		});
	});

	it('still answers a sample that took over a minute', async () => {
		vi.useFakeTimers();
		let ready = false;
		vi.spyOn(client, 'fetchInSession').mockImplementation(async () =>
			ready
				? new Response('x', { status: 206, headers: { 'Content-Range': 'bytes 0-0/6000000' } })
				: new Response(null, { status: 404 })
		);

		const waiting = waitForSample('j1');
		await vi.advanceTimersByTimeAsync(90_000);
		ready = true;
		await vi.advanceTimersByTimeAsync(1000);

		await expect(waiting).resolves.toBe(6_000_000);
	});

	it('stops asking once the sample has failed', async () => {
		const asked = vi
			.spyOn(client, 'fetchInSession')
			.mockResolvedValue(new Response(null, { status: 410 }));

		await expect(waitForSample('j1')).resolves.toBeNull();
		expect(asked).toHaveBeenCalledTimes(1);
	});

	it('gives up after as many tries as it was given', async () => {
		vi.useFakeTimers();
		const asked = vi
			.spyOn(client, 'fetchInSession')
			.mockResolvedValue(new Response(null, { status: 404 }));

		const waiting = waitForSample('j1', 2);
		await vi.advanceTimersByTimeAsync(2000);

		await expect(waiting).resolves.toBeNull();
		expect(asked).toHaveBeenCalledTimes(2);
	});
});

describe("the whole copy, off the sample's size", () => {
	it('is the sample as many times over as the file is longer, and its sound', () => {
		const started = { job_id: 'j1', whole_over_sample: 5, sound_bytes: 480_000 };
		expect(wholeCopy(6_000_000, started)).toBe(30_480_000);
	});

	it('is not said where the size or the length is not known', () => {
		expect(wholeCopy(0, { job_id: 'j1', whole_over_sample: 5, sound_bytes: 0 })).toBeNull();
		expect(wholeCopy(6, { job_id: 'j1', whole_over_sample: null, sound_bytes: 0 })).toBeNull();
	});
});
