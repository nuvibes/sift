/*
 * A large delete takes its files off the wall at the press, in one update, and they stay off.
 *
 * The task deletes a page of files at a time and rings the library bell after each, and the wall
 * reads its page again on that bell. The server still lists the files not reached yet, so a re-read
 * that took its answer whole would put them back and they would leave again a page at a time.
 */

import { flushSync } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Selection } from '$lib/components/common';
import { filesLeaving } from '$lib/library/changes.svelte';
import { AssetActions, FOLLOW_EVERY_MS, type Actionable } from './actions.svelte';
import { Grid } from './grid.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {}
}));

const mocked = vi.mocked(api);
/** More than a page of the wall, so the re-reads reach files it had not drawn. */
const SELECTED = 300;

/** The library as the server holds it: one file goes per tick of the task. */
function library(ids: string[]) {
	const left = [...ids];
	mocked.get.mockImplementation((async (
		_path: string,
		options: { query: Record<string, number> }
	) => {
		const at = Number(options.query.offset ?? 0);
		const size = Number(options.query.limit ?? 96);
		return {
			items: left.slice(at, at + size).map((id) => ({ id, width: 1920, height: 1080 })),
			total: left.length,
			offset: at,
			limit: size,
			complete: true
		};
	}) as never);
	mocked.post.mockImplementation((async (
		path: string,
		options: { body: { asset_ids: string[] } }
	) => {
		if (path === '/assets/delete') return { changed: 0, skipped: 0, job_id: 'job' };
		left.shift();
		const asked = options.body.asset_ids;
		const gone = asked.filter((id) => !left.includes(id));
		return {
			state: left.length ? 'running' : 'done',
			progress: 1 - left.length / ids.length,
			gone
		};
	}) as never);
}

beforeEach(() => {
	// The press is timed on the real clock; only the follower's waits are faked.
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
	vi.clearAllMocks();
});
afterEach(() => vi.useRealTimers());

it('takes every selected tile off at the press in one update, and a re-read leaves them off', async () => {
	const ids = Array.from({ length: SELECTED }, (_, n) => `f${String(n).padStart(4, '0')}`);
	library(ids);
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	await grid.loadAt({}, { at: 0 });
	const onWall = grid.items.length;
	expect(onWall).toBeGreaterThan(0);

	let updates = 0;
	const stop = $effect.root(() => {
		$effect(() => {
			void grid.items;
			updates += 1;
		});
	});
	flushSync();
	updates = 0;

	const actions = new AssetActions<Actionable>({
		lookup: () => undefined,
		selection: new Selection(),
		forget: (id) => grid.forget(id),
		forgetMany: (gone) => grid.forgetMany(gone)
	});
	const perFile = vi.spyOn(grid, 'forget');
	const pressed = performance.now();
	await actions.remove(ids, 'disk');
	flushSync();
	const pressMs = performance.now() - pressed;
	expect(grid.items).toEqual([]);
	expect(updates).toBe(1);
	expect(perFile).not.toHaveBeenCalled();

	// The bell after each page of the task: the wall reads its page again, and stays empty.
	let emptyAt = 0;
	for (let tick = 1; tick <= SELECTED; tick += 1) {
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		await grid.loadAt({}, { at: 0 }, { quiet: true });
		flushSync();
		if (grid.items.length > 0) emptyAt = tick + 1;
	}
	process.stdout.write(
		`delete of ${SELECTED}: ${onWall} tiles on the wall, ${updates} wall updates, ` +
			`press ${pressMs.toFixed(1)} ms, empty from tick ${emptyAt}\n`
	);
	expect(emptyAt).toBe(0);
	expect(filesLeaving.size).toBe(0);
	stop();
});

it('puts a file the delete failed on back where the order puts it, once the delete ends', async () => {
	const ids = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o', 'p'];
	const picked = [...ids, ...ids.map((id) => `${id}2`)];
	const stays = ['c', 'h2'];
	mocked.get.mockImplementation((async () => ({
		items: picked
			.filter((id) => stays.includes(id) || !ended)
			.map((id) => ({ id, width: 1920, height: 1080 })),
		total: ended ? stays.length : picked.length,
		offset: 0,
		limit: 96,
		complete: true
	})) as never);
	let ended = false;
	mocked.post.mockImplementation((async (path: string) => {
		if (path === '/assets/delete') return { changed: 0, skipped: 0, job_id: 'job' };
		ended = true;
		const note = 'Deleted 30 files from disk. 2 are open in another program and stayed.';
		return { state: 'failed', progress: 1, note, gone: picked.filter((id) => !stays.includes(id)) };
	}) as never);
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	await grid.loadAt({}, { at: 0 });
	const actions = new AssetActions<Actionable>({
		lookup: () => undefined,
		selection: new Selection(),
		forgetMany: (gone) => grid.forgetMany(gone)
	});

	await actions.remove(picked, 'disk');
	await grid.loadAt({}, { at: 0 }, { quiet: true });
	expect(grid.items).toEqual([]);

	await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
	await grid.loadAt({}, { at: 0 }, { quiet: true });
	expect(grid.items.map((item) => item.id)).toEqual(['c', 'h2']);
	expect(filesLeaving.size).toBe(0);
});

it('is not called empty while a delete took its rows off and more files are counted', async () => {
	const shown = ['a', 'b', 'c'];
	mocked.get.mockImplementation((async () => ({
		items: shown.map((id) => ({ id, width: 1920, height: 1080 })),
		total: 10,
		offset: 0,
		limit: 96,
		complete: false
	})) as never);
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	await grid.loadAt({}, { at: 0 });
	expect(grid.nothingToDraw).toBe(false);

	// The press: the selection is held as leaving and its rows come off the wall.
	filesLeaving.hold(shown);
	grid.forgetMany(shown);
	expect([grid.items.length, grid.total]).toEqual([0, 7]);
	expect(grid.nothingToDraw, 'seven files are still counted').toBe(false);

	// The delete ended and the wall read again: an answer of nothing is empty.
	filesLeaving.release(shown);
	mocked.get.mockImplementation((async () => ({
		items: [],
		total: 0,
		offset: 0,
		limit: 96,
		complete: true
	})) as never);
	await grid.loadAt({}, { at: 0 }, { quiet: true });
	expect(grid.nothingToDraw).toBe(true);
});

it('lets go of the first file it took off once a page lands with no delete under way', async () => {
	library(['a', 'b', 'c']);
	const grid = new Grid();
	grid.containerWidth = 1600;
	grid.screenHeight = 1000;
	await grid.loadAt({}, { at: 0 });
	filesLeaving.hold(['a']);
	grid.forgetMany(['a']);
	await grid.loadAt({}, { at: 0 }, { quiet: true });
	expect(grid.forgottenFirst, 'a re-read during the delete lost it').toBe('a');

	filesLeaving.release(['a']);
	await grid.loadAt({}, { at: 0 }, { quiet: true });
	expect(grid.items.map((one) => one.id)).toEqual(['a', 'b', 'c']);
	expect(grid.forgottenFirst).toBeUndefined();
});
