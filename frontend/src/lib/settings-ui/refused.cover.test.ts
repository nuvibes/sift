import { afterEach, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { Refused } from './refused.svelte';

afterEach(() => {
	vi.restoreAllMocks();
});

it('reads the save log by itself, without the files that were refused', async () => {
	const saved = { id: 's1', name: 'marram.mp4' };
	const get = vi.spyOn(api, 'get').mockResolvedValue({ items: [saved], total: 72 } as never);
	const refused = new Refused();

	await refused.loadSaves();

	expect(get).toHaveBeenCalledExactlyOnceWith('/save-log', { query: { limit: 50 } });
	expect(refused.saves).toEqual([saved]);
	expect(refused.savesTotal).toBe(72);
	expect(refused.loaded).toBe(true);
});

it('says why files could not be brought back, and leaves the list as it was', async () => {
	const get = vi.spyOn(api, 'get');
	const post = vi
		.spyOn(api, 'post')
		.mockRejectedValue(new ApiError(409, 'A scan is running. Try again when it ends.'));
	const refused = new Refused();
	const file = { root_id: 'r1', rel_path: 'marram.mp4' };

	const pressing = refused.bringBack([file]);
	expect(refused.busy).toBe(true);

	await expect(pressing).resolves.toBe('A scan is running. Try again when it ends.');
	expect(refused.busy).toBe(false);
	expect(post).toHaveBeenCalledExactlyOnceWith('/library/rejections/bring-back', {
		body: { files: [file], every_removed: false }
	});
	expect(get).not.toHaveBeenCalled();
});
