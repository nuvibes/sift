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
import { thing, wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';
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
			'Moved one file',
			'Moving 2 files to another drive. You can follow the move under Settings > Tasks and Activity.',
			'It is open'
		]);
	});

	it('names the one file and the folder it went to, each a link', async () => {
		post.mockResolvedValueOnce({ ...WROTE, changed: 1, queued: 0, left: [] } as never);
		await wall().actions.move(['a'], 'd1', null, 'Summer');
		expect(vi.mocked(toasts.show).mock.calls[0][0]).toEqual([
			'Moved ',
			thing('asset', 'a', 'a.mp4'),
			' to ',
			thing('folder', 'd1', 'Summer')
		]);
		post.mockResolvedValueOnce({ ...WROTE, changed: 0, queued: 1, left: [] } as never);
		await wall().actions.move(['a'], 'd1');
		expect(said().at(-1)).toBe(
			'Moving a.mp4 to another drive. You can follow the move under Settings > Tasks and Activity.'
		);
	});

	it('names the files that stayed, before why', async () => {
		post.mockResolvedValueOnce({
			...WROTE,
			changed: 0,
			skipped: 2,
			queued: 0,
			reason: 'That folder is read-only.',
			left: [
				{ asset_id: 'a', name: 'a.mp4' },
				{ asset_id: 'b', name: 'b.mp4' }
			]
		} as never);
		await wall().actions.move(['a', 'b'], 'd1');
		expect(said()).toEqual(["a.mp4 and b.mp4 couldn't be moved. That folder is read-only."]);
	});

	it.each([
		['of one file', { changed: 1, moves: ['m1'] }, ['m1']],
		[
			'of several, a task moving the others',
			{ changed: 2, queued: 1, moves: ['m1', 'm2'] },
			['m1', 'm2']
		],
		['of none', { changed: 1, moves: [] }, null]
	])('offers an Undo %s, for the moves the answer names', async (_name, answer, moves) => {
		post.mockResolvedValueOnce({ ...WROTE, queued: 0, ...answer } as never);
		await wall().actions.move(['a', 'b'].slice(0, answer.changed), 'd1');
		const action = vi.mocked(toasts.show).mock.calls[0][1]?.action;
		expect(action?.label).toBe(moves ? 'Undo' : undefined);
		if (!action) return;
		post.mockClear();
		post.mockResolvedValueOnce({ undone: answer.changed, of: answer.changed } as never);
		action.run();
		await vi.waitFor(() => expect(said().at(-1)).toMatch(/^Undone: Moved /));
		expect(post.mock.calls).toEqual([['/moves/undo', { body: { move_ids: moves } }]]);
	});

	it('takes back a move of two requests, the newest files first, and says what stayed', async () => {
		const ids = Array.from({ length: 600 }, (_, at) => `f${at}`);
		post.mockImplementation((async (
			_path: string,
			{ body }: { body: { asset_ids: string[] } }
		) => ({
			...WROTE,
			queued: 0,
			changed: body.asset_ids.length,
			moves: body.asset_ids
		})) as never);
		await wall().actions.move(ids, 'd1');
		const action = vi.mocked(toasts.show).mock.calls[0][1]?.action;
		post.mockReset();
		post
			.mockResolvedValueOnce({ undone: 500, of: 500, said: null } as never)
			.mockResolvedValueOnce({ undone: 98, of: 100, said: 'Two stayed.' } as never);
		action?.run();
		await vi.waitFor(() => expect(said().at(-1)).toBe("598 of 600 undone. 2 couldn't be undone"));
		expect(
			post.mock.calls.map(
				(call: unknown[]) => (call[1] as { body: { move_ids: string[] } }).body.move_ids
			)
		).toEqual([ids.slice(100), ids.slice(0, 100)]);
	});

	it('says why the file of an Undo stayed', async () => {
		post.mockResolvedValueOnce({ ...WROTE, queued: 0, changed: 1, moves: ['m1'] } as never);
		await wall().actions.move(['a'], 'd1');
		const action = vi.mocked(toasts.show).mock.calls[0][1]?.action;
		post.mockResolvedValueOnce({ undone: 0, of: 1, said: 'It has moved since.' } as never);
		action?.run();
		await vi.waitFor(() => expect(said().at(-1)).toBe('It has moved since.'));
	});

	it('gives the reason of several files in the plural', async () => {
		post.mockResolvedValueOnce({
			...WROTE,
			changed: 0,
			skipped: 2,
			queued: 0,
			reason: 'Sift has the file open.',
			reason_many: 'Sift has the files open.'
		} as never);
		await wall().actions.move(['a', 'b'], 'd1');
		expect(said()).toEqual(['Sift has the files open.']);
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

	it('names the files that are back, the rest of them a press away', async () => {
		const left = IDS.slice(0, 3).map((id) => ({ asset_id: id, name: `${id}.mp4` }));
		await handed('sift', { state: 'done', gone: IDS.slice(1), left: left.slice(0, 1) });
		expect(ended()?.[1]).toEqual([
			thing('asset', 'f0', 'f0.mp4'),
			" wasn't removed and is back where it was"
		]);
		const note = 'Deleted 7 files from disk. 3 files failed.';
		await handed('disk', { state: 'failed', note, gone: IDS.slice(3), left });
		expect(wordsOf(ended()![1])).toBe(`${note} f0.mp4 and 2 more are back where they were.`);
		const [, , more] = ended()![1] as ToastPiece[];
		expect(more.rest?.filter((one) => one.id).map((one) => one.id)).toEqual(['f1', 'f2']);
	});

	it('leaves a stopped delete to its note: what stayed was only not reached', async () => {
		const note = 'Deleted 1 file from disk. Stopped with 9 files still to do.';
		const left = [{ asset_id: 'f1', name: 'f1.mp4' }];
		await handed('disk', { state: 'canceled', note, gone: ['f0'], left });
		expect(ended()?.[1]).toBe(note);
	});

	it('names the one file that went, with no link once it has left Sift', async () => {
		post.mockResolvedValue({ ...WROTE, changed: 1 } as never);
		await wall().actions.remove(['a'], 'sift');
		await wall([file('a', { concealed: true })]).actions.remove(['a'], 'disk');
		post.mockResolvedValue({
			...WROTE,
			changed: 1,
			skipped: 1,
			moved: 0,
			in_use: 0,
			reason: 'It is read-only.',
			left: [{ asset_id: 'a', name: 'a.mp4', why: 'other' }]
		} as never);
		await wall().actions.remove(['a', 'b'], 'disk');
		expect(said()).toEqual([
			'Removed a.mp4 from Sift. The file is still on disk.',
			'Deleted the file from disk',
			'Deleted b.mp4 from disk',
			"a.mp4 couldn't be removed. It is read-only."
		]);
	});

	it('counts every copy a delete from disk took, as its question did', async () => {
		const took = async (ids: string[], extra_copies: number, items?: Actionable[]) => {
			post.mockResolvedValue({ ...WROTE, changed: ids.length, extra_copies } as never);
			await wall(items).actions.remove(ids, 'disk');
		};
		await took(['a'], 1);
		await took(['a'], 2);
		await took(['a'], 1, [file('a', { concealed: true })]);
		await took(['a', 'b'], 3);
		await wall().actions.remove(['a', 'b'], 'sift');
		await took(['a', 'b'], 0);
		expect(said()).toEqual([
			'Deleted both copies of a.mp4 from disk',
			'Deleted all 3 copies of a.mp4 from disk',
			'Deleted both copies of the file from disk',
			'Deleted 5 copies of 2 files from disk',
			'Removed 2 files from Sift. The files are still on disk.',
			'Deleted 2 files from disk'
		]);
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
