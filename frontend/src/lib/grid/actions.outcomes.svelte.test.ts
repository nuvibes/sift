// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the shared verbs say when a write did not land, how a delete handed to a task ends, moving
 * to another drive, saving, and copying a link. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	saveAsset: vi.fn(async (_file: unknown) => undefined),
	saveEach: vi.fn(async (_files: unknown) => undefined),
	copyText: vi.fn(async (_text: string) => true)
}));
vi.mock('$lib/capture/copy-out', async (importActual) => ({
	...(await importActual<typeof import('$lib/capture/copy-out')>()),
	saveAsset: mocks.saveAsset,
	saveEach: mocks.saveEach
}));
vi.mock('$lib/shell/clipboard', async (importActual) => ({
	...(await importActual<typeof import('$lib/shell/clipboard')>()),
	copyText: mocks.copyText
}));

import { api, ApiError } from '$lib/api/client';
import { Selection } from '$lib/components/common';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { tags } from '$lib/entity/tags.svelte';
import { songs } from '$lib/entity/songs.svelte';
import { collections } from '$lib/library/collections.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { people } from '$lib/people/people.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { AssetActions, FOLLOW_EVERY_MS, type Actionable } from './actions.svelte';

const WROTE = { changed: 2, skipped: 0, reason: null, reason_many: null, vault_locked: false };
const PIER = [{ id: 'x1', name: 'Pier' }];

const file = (id: string, over: Partial<Actionable> = {}): Actionable =>
	({
		id,
		media_type: 'video',
		concealed: false,
		original_filename: `${id}.mp4`,
		...over
	}) as Actionable;

let post: ReturnType<typeof vi.spyOn>;
const said = () => vi.mocked(toasts.show).mock.calls.map(([words]) => wordsOf(words));

function wall(items: Actionable[] = [file('a'), file('b')]) {
	const selection = new Selection();
	selection.toggle('a');
	const refresh = vi.fn();
	const actions = new AssetActions<Actionable>({
		lookup: (id) => items.find((one) => one.id === id),
		selection,
		forget: vi.fn(),
		refresh
	});
	return { actions, selection, refresh };
}

beforeEach(() => {
	post = vi.spyOn(api, 'post');
	vi.spyOn(toasts, 'show').mockReturnValue(7);
	vi.spyOn(toasts, 'settle').mockImplementation(() => undefined);
	vi.spyOn(toasts, 'advance').mockImplementation(() => undefined);
	vi.spyOn(toasts, 'has').mockReturnValue(true);
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	mocks.copyText.mockResolvedValue(true);
});

/* Each verb, the store's write it makes, and what it says when that breaks. */
const VERBS: [
	'tag' | 'collect' | 'assign' | 'site' | 'photoSet' | 'song',
	() => unknown,
	string
][] = [
	[
		'tag',
		() => vi.spyOn(tags, 'assign').mockRejectedValue(new Error('no')),
		"Sift couldn't add the tags"
	],
	[
		'collect',
		() => vi.spyOn(collections, 'add').mockRejectedValue(new Error('no')),
		"Sift couldn't add the files to the Collection"
	],
	[
		'assign',
		() => vi.spyOn(people, 'assign').mockRejectedValue(new Error('no')),
		"Sift couldn't add the person to the files"
	],
	[
		'site',
		() => vi.spyOn(people, 'filedUnder').mockRejectedValue(new Error('no')),
		"Sift couldn't add the files to the Site"
	],
	[
		'photoSet',
		() => vi.spyOn(photoSets, 'add').mockRejectedValue(new Error('no')),
		"Sift couldn't add the files to the Photo Set"
	],
	[
		'song',
		() => vi.spyOn(songs, 'add').mockRejectedValue(new Error('no')),
		"Sift couldn't add the files to the song"
	]
];

describe.each(VERBS)('%s', (verb, breakIt, sentence) => {
	it('says it did not work, and keeps the selection to try again', async () => {
		breakIt();
		const { actions, selection } = wall();
		expect(await actions[verb](['a', 'b'], PIER)).toBeNull();
		expect(said()).toEqual([sentence]);
		expect(selection.has('a')).toBe(true);
	});

	it('does nothing with nothing picked', async () => {
		expect(await wall().actions[verb](['a'], [])).toBeNull();
		expect(post).not.toHaveBeenCalled();
		expect(said()).toEqual([]);
	});
});

describe('a song', () => {
	it('takes the files, named in what is said, and the selection is let go', async () => {
		vi.spyOn(songs, 'add').mockResolvedValue(WROTE);
		const { actions, selection } = wall();
		await actions.song(['a', 'b'], PIER);
		expect(songs.add).toHaveBeenCalledWith('x1', ['a', 'b']);
		expect(said()).toEqual(['2 files were added to the song Pier']);
		expect(selection.has('a')).toBe(false);
	});

	it('keeps the selection when the picker stays open, and says what was left out', async () => {
		vi.spyOn(songs, 'add').mockResolvedValue({ ...WROTE, changed: 0, skipped: 2 });
		const { actions, selection } = wall();
		await actions.song(['a', 'b'], PIER, { keepSelection: true });
		expect(said()).toEqual(["2 files couldn't be included."]);
		expect(selection.has('a')).toBe(true);
	});
});

describe('moving to a folder', () => {
	it('says how many went, how many a task is taking to another drive, and why any stayed', async () => {
		post.mockResolvedValue({
			...WROTE,
			changed: 1,
			skipped: 1,
			queued: 2,
			reason: 'It is open'
		} as never);
		await wall().actions.move(['a', 'b'], 'd1');
		expect(said()).toEqual([
			'Moved the file',
			'Moving 2 files to another drive. You can follow the move under Settings > Tasks and Activity.',
			'It is open'
		]);
	});

	it('names the one copy only for one file', async () => {
		post.mockResolvedValue({ ...WROTE, queued: 0 } as never);
		await wall().actions.move(['a'], 'd1', 'l1');
		await wall().actions.move(['a', 'b'], 'd1', 'l1');
		expect(post.mock.calls.map((call: unknown[]) => (call[1] as { body: object }).body)).toEqual([
			{ asset_ids: ['a'], folder_id: 'd1', location_id: 'l1' },
			{ asset_ids: ['a', 'b'], folder_id: 'd1' }
		]);
	});
});

describe('a delete', () => {
	const IDS = Array.from({ length: 10 }, (_, n) => `f${n}`);

	async function handed(mode: 'sift' | 'disk', ...answers: object[]) {
		vi.useFakeTimers();
		post.mockResolvedValueOnce({ ...WROTE, changed: 0, job_id: 'j1' } as never);
		for (const one of answers)
			post.mockResolvedValueOnce({ gone: [], progress: 1, ...one } as never);
		await wall().actions.remove(IDS, mode);
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS * Math.max(1, answers.length));
	}
	const ended = () => vi.mocked(toasts.settle).mock.calls.at(-1);

	it('says where to look when the task failed', async () => {
		await handed('disk', { state: 'failed' });
		expect(ended()).toEqual([7, "The delete didn't finish. Open Activity to see why.", 'error']);
	});

	it('says how many files are back where they were', async () => {
		await handed('sift', { state: 'done', gone: IDS.slice(1) });
		expect(ended()).toEqual([7, "One file wasn't removed and is back where it was", 'error']);
		await handed('disk', { state: 'done', gone: IDS.slice(3) });
		expect(ended()).toEqual([7, "3 files weren't deleted and are back where they were", 'error']);
	});

	it('says how far it got when it was stopped', async () => {
		await handed('sift', { state: 'canceled', progress: 0.4 });
		expect(ended()?.[1]).toBe('Canceled after removing 4 of 10 files from Sift');
	});

	it('says it could not be followed when its progress cannot be read', async () => {
		vi.useFakeTimers();
		post
			.mockResolvedValueOnce({ ...WROTE, changed: 0, job_id: 'j1' } as never)
			.mockRejectedValueOnce(new Error('no'));
		await wall().actions.remove(IDS, 'disk');
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(ended()).toEqual([
			7,
			"Sift lost track of the delete's progress. Open Activity to see whether the delete finished.",
			'error'
		]);
	});

	it("says a refusal in the server's words, and lets the selection go", async () => {
		post.mockRejectedValue(new ApiError(403, 'no', 'Only an admin can delete'));
		const { actions, selection, refresh } = wall();
		await actions.remove(['a'], 'sift');
		expect(said()).toEqual(['Only an admin can delete']);
		expect(selection.has('a')).toBe(false);
		expect(refresh).toHaveBeenCalled();
	});
});

describe('saving and copying', () => {
	it('saves one file as itself, and several without the ones kept hidden', async () => {
		const items = [file('a'), file('b', { concealed: true }), file('c')];
		await wall(items).actions.save(['a']);
		expect(mocks.saveAsset).toHaveBeenCalledWith(items[0]);
		await wall(items).actions.save(['a', 'b', 'gone', 'c']);
		expect(mocks.saveEach).toHaveBeenCalledWith([items[0], items[2]]);
	});

	it("copies a file's own address, and says so either way", async () => {
		const { actions } = wall();
		await actions.copyLink('a');
		expect(mocks.copyText).toHaveBeenCalledWith(`${location.origin}/asset/a`);
		mocks.copyText.mockResolvedValue(false);
		await actions.copyLink('a');
		expect(said()).toEqual(['Link copied', "The link couldn't be copied"]);
	});
});
