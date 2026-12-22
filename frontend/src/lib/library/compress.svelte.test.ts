// SPDX-License-Identifier: AGPL-3.0-or-later
/* Compressing: what is asked of the server, waiting for a sample, and the words for what was
 * done. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import * as client from '$lib/api/client';
import {
	madeBy,
	megabytes,
	preflight,
	sample,
	sampleUrl,
	start,
	waitForSample,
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

describe('waiting for the sample', () => {
	it('keeps asking through a not-yet and a dropped request, one byte at a time', async () => {
		vi.useFakeTimers();
		const asked = vi
			.spyOn(client, 'fetchInSession')
			.mockResolvedValueOnce(new Response(null, { status: 404 }))
			.mockRejectedValueOnce(new TypeError('dropped'))
			.mockResolvedValueOnce(new Response('x', { status: 206 }));

		const waiting = waitForSample('j1');
		await vi.advanceTimersByTimeAsync(2000);

		await expect(waiting).resolves.toBe(true);
		expect(asked).toHaveBeenCalledTimes(3);
		expect(asked).toHaveBeenLastCalledWith('/api/compress/samples/j1', {
			method: 'GET',
			headers: { Range: 'bytes=0-0' }
		});
	});

	it('gives up after as many tries as it was given', async () => {
		vi.useFakeTimers();
		const asked = vi
			.spyOn(client, 'fetchInSession')
			.mockResolvedValue(new Response(null, { status: 404 }));

		const waiting = waitForSample('j1', 2);
		await vi.advanceTimersByTimeAsync(2000);

		await expect(waiting).resolves.toBe(false);
		expect(asked).toHaveBeenCalledTimes(2);
	});
});

describe('the words', () => {
	it('gives a size with one decimal below ten and none above', () => {
		expect(megabytes(1.26 * 1024 * 1024)).toBe('1.3 MB');
		expect(megabytes(10.4 * 1024 * 1024)).toBe('10 MB');
	});

	it('names what was done, and falls back for something it has no verb for', () => {
		expect(madeBy('crop')).toBe('Cropped from');
		expect(madeBy('clip')).toBe('Trimmed from');
		expect(madeBy('trim')).toBe('Trimmed from');
		expect(madeBy('something-new')).toBe('Created from');
	});
});
