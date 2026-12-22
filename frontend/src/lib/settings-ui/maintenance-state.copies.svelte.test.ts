// SPDX-License-Identifier: AGPL-3.0-or-later
/* The duplicate screens' other presses: which copy of a file is kept, letting copies go in one
 * press, comparing the library now, and telling files what their copies know. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { taskList } from '$lib/jobs/tasks.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { Maintenance, type Redundancy } from './maintenance-state.svelte';

const file = (sizes: (number | null)[]): Redundancy =>
	({
		asset_id: 'f1',
		copies: sizes.map((size_bytes, at) => ({ location_id: `l${at}`, size_bytes }))
	}) as unknown as Redundancy;

beforeEach(() => {
	vi.spyOn(api, 'get');
	vi.spyOn(api, 'post');
	vi.spyOn(taskList, 'run').mockResolvedValue(undefined as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

const refuse = () => new ApiError(409, 'no', 'Those files moved');

describe('which copy is kept', () => {
	it('is the largest until somebody marks another, and only one that is there', () => {
		const view = new Maintenance();
		const one = file([null, 900, 400]);
		expect(view.copyKeeperOf(one)).toBe('l1');

		view.chooseCopy(one, 'l2');
		expect(view.copyKeeperOf(one)).toBe('l2');
		view.chooseCopy(one, 'gone');
		expect(view.copyKeeperOf(one)).toBe('l1');
		expect(view.copyKeeperOf(file([]))).toBeNull();
	});
});

describe('letting copies go', () => {
	const RELEASES = [{ asset_id: 'f1', location_id: 'l1' }];

	it('sends the page in one press, and nothing for an empty one', async () => {
		vi.mocked(api.post).mockResolvedValue({ released: 1, refused: 0 } as never);
		const view = new Maintenance();
		expect(await view.releaseMany([])).toEqual({ released: 0, refused: 0 });
		expect(api.post).not.toHaveBeenCalled();

		expect(await view.releaseMany(RELEASES)).toEqual({ released: 1, refused: 0 });
		expect(api.post).toHaveBeenCalledWith('/reclaim/release-many', {
			body: { releases: RELEASES }
		});
	});

	it('answers a refusal as a sentence, and leaves the presses usable', async () => {
		vi.mocked(api.post).mockRejectedValue(refuse());
		const view = new Maintenance();
		expect(await view.releaseMany(RELEASES)).toBe('Those files moved');
		expect(await view.release('f1', 'l1')).toBe('Those files moved');
		expect(view.busy).toBe(false);
	});
});

describe('comparing the library now', () => {
	it('starts the task, and answers only when it was refused', async () => {
		const view = new Maintenance();
		expect(await view.scanNow()).toBeUndefined();
		expect(taskList.run).toHaveBeenCalledWith('duplicates', 'now');

		vi.mocked(taskList.run).mockRejectedValue(new TypeError('dropped'));
		expect(await view.scanNow()).toBe(UNREACHABLE);
		expect(view.busy).toBe(false);
	});
});

describe('telling files what their copies know', () => {
	it('says how many it could tell, tells them, and counts again', async () => {
		vi.mocked(api.get)
			.mockResolvedValueOnce({ groups: 2, files: 3 } as never)
			.mockResolvedValueOnce({ groups: 0, files: 0 } as never);
		vi.mocked(api.post).mockResolvedValue({ files: 3 } as never);
		const view = new Maintenance();

		await view.loadCarry();
		expect(view.carry).toEqual({ groups: 2, files: 3 });
		expect(view.loaded).toBe(true);

		expect(await view.carryEverywhere()).toEqual({ files: 3 });
		expect(api.post).toHaveBeenCalledWith('/dedup/carry/all');
		expect(view.carry).toEqual({ groups: 0, files: 0 });
	});

	it('says why it could not, and never that it loaded', async () => {
		vi.mocked(api.get).mockRejectedValue(refuse());
		vi.mocked(api.post).mockRejectedValue(refuse());
		const view = new Maintenance();
		await view.loadCarry();
		expect(view.problem).toBe('Those files moved');
		expect(view.loaded).toBe(false);
		expect(view.loading).toBe(false);
		expect(await view.carryEverywhere()).toBe('Those files moved');
	});
});
