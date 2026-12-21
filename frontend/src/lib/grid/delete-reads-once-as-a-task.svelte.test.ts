// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A delete of more files than the wall loaded: once it is a task the server leaves its files out,
 * so the wall reads once at once and draws the files it had not loaded, under the server's total,
 * and once more when the task ends, which brings back a file it did not take.
 */

import { flushSync } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Selection } from '$lib/components/common';
import { filesLeaving, libraryChanges } from '$lib/library/changes.svelte';
import { AssetActions, FOLLOW_EVERY_MS, type Actionable } from './actions.svelte';
import { Grid } from './grid.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

const mocked = vi.mocked(api);

beforeEach(() => {
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
	vi.clearAllMocks();
});
afterEach(() => vi.useRealTimers());

it('reads once when the delete is a task and once when it ends', async () => {
	const library = Array.from({ length: 300 }, (_, n) => `f${String(n).padStart(3, '0')}`);
	const picked = library.slice(0, 200);
	const stays = picked[5];
	let held: string[] = [];
	let ended = false;
	mocked.get.mockImplementation((async (
		_path: string,
		options: { query: Record<string, number> }
	) => {
		const listed = library.filter((id) => !held.includes(id));
		const at = Number(options.query.offset ?? 0);
		const size = Number(options.query.limit ?? 96);
		return {
			items: listed.slice(at, at + size).map((id) => ({ id, width: 1920, height: 1080 })),
			total: listed.length,
			offset: at,
			limit: size,
			complete: true
		};
	}) as never);
	mocked.post.mockImplementation((async (path: string) => {
		if (path === '/assets/delete') {
			held = [...picked];
			return { changed: 0, skipped: 0, job_id: 'job' };
		}
		ended = true;
		const gone = picked.filter((id) => id !== stays);
		library.splice(0, library.length, ...library.filter((id) => !gone.includes(id)));
		held = [];
		return { state: 'done', progress: 1, note: null, gone };
	}) as never);

	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	await grid.loadAt({}, { at: 0 });
	expect(grid.items.length).toBeLessThan(picked.length);
	let reads = 0;
	let reading: Promise<void> = Promise.resolve();
	// A wall on screen re-reads on this tab's own ring, as `whenChanged` has it.
	libraryChanges.subscribe(() => {
		reads += 1;
		reading = grid.loadAt({}, { at: 0 }, { quiet: true });
	});
	const actions = new AssetActions<Actionable>({
		lookup: () => undefined,
		selection: new Selection(),
		forgetMany: (gone) => grid.forgetMany(gone)
	});

	await actions.remove(picked, 'disk');
	await reading;
	flushSync();
	expect(reads).toBe(1);
	expect(grid.items[0]?.id).toBe('f200');
	expect(grid.total).toBe(100);

	await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
	await reading;
	flushSync();
	expect(ended).toBe(true);
	expect(reads).toBe(2);
	expect(grid.items[0]?.id).toBe(stays);
	expect(grid.total).toBe(101);
	expect(filesLeaving.size).toBe(0);
});
