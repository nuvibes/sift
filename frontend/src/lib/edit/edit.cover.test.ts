// SPDX-License-Identifier: AGPL-3.0-or-later
/* Cutting a stretch of a video into a clip: what is asked of the server, and what a refusal says. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get: vi.fn(), post } }));

import { clipTheStretch } from './edit.svelte';

beforeEach(() => {
	post.mockReset().mockResolvedValue({ allowed: true });
});

describe('a clip of a stretch', () => {
	it('is checked first and then made from the same request, in whole milliseconds', async () => {
		expect(await clipTheStretch('a/1', -3.2, 1500.6, { asLoop: true })).toEqual({ made: true });
		const body = {
			steps: [{ operation: 'clip', start_ms: 0, duration_ms: 1501 }],
			as_loop: true
		};
		expect(post.mock.calls).toEqual([
			['/assets/a%2F1/edit/preflight', { body }],
			['/assets/a%2F1/edit', { body }]
		]);
	});

	it('is refused without asking where the start and the end are the same place', async () => {
		const refused = {
			made: false,
			because: "There's nothing between the start and the end to save."
		};
		expect(await clipTheStretch('a1', 1000, 0)).toEqual(refused);
		expect(await clipTheStretch('a1', 1000, Number.NaN)).toEqual(refused);
		expect(post).not.toHaveBeenCalled();
	});

	it("says the server's reason for a refusal, or its own where there is none, and makes nothing", async () => {
		post.mockResolvedValueOnce({ allowed: false, reason: 'This file is offline.' });
		expect(await clipTheStretch('a1', 0, 1000)).toEqual({
			made: false,
			because: 'This file is offline.'
		});
		post.mockResolvedValueOnce({ allowed: false, reason: null });
		expect(await clipTheStretch('a1', 0, 1000)).toEqual({
			made: false,
			because: "Sift can't save this part of the video as a clip."
		});
		expect(post.mock.calls.map(([path]) => path)).toEqual(
			Array(2).fill('/assets/a1/edit/preflight')
		);
	});

	it('says it could not be saved where the server fails after allowing it', async () => {
		post.mockResolvedValueOnce({ allowed: true }).mockRejectedValueOnce(new Error('gone'));
		expect(await clipTheStretch('a1', 0, 1000)).toEqual({
			made: false,
			because: "Sift couldn't save the clip."
		});
	});
});
