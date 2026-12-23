import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { Tidy } from './tidy.svelte';

let jobs: () => Promise<unknown>;

beforeEach(() => {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/tidy') {
			return {
				leftovers: [{ name: 'gone-files', count: 4, job: 'tidy_gone', surveyed_at: null }],
				surveying: false
			} as never;
		}
		if (path === '/jobs') return (await jobs()) as never;
		return { total: 0 } as never;
	});
});

afterEach(() => {
	vi.restoreAllMocks();
});

it('says why making every picture again was refused, and can be pressed again', async () => {
	vi.spyOn(api, 'post').mockRejectedValue(new ApiError(409, 'The task is already running'));
	const tidy = new Tidy();

	const pressing = tidy.rebuildThumbnails();
	expect(tidy.busy).toBe(true);

	await expect(pressing).resolves.toBe('The task is already running');
	expect(tidy.busy).toBe(false);
	expect(tidy.rebuilding).toBeNull();
});

it('keeps what a row last said of its task while the queue cannot be read', async () => {
	const note = 'Deleted 3 entries.';
	const ended = { id: 'j1', state: 'done', progress: 1, note, updated_at: 5 };
	jobs = async () => ({ jobs: [ended] });
	const tidy = new Tidy();
	await tidy.load();
	await tidy.follow();
	expect(tidy.runs['gone-files']?.note).toBe(note);

	jobs = () => Promise.reject(new Error('no answer'));
	await tidy.follow();
	expect(tidy.runs['gone-files']?.note).toBe(note);

	jobs = async () => ({ jobs: [] });
	await tidy.follow();
	expect(tidy.runs['gone-files']).toBeUndefined();
});
