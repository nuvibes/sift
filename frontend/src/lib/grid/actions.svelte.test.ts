/* The actions a bar and a menu share: what they run over, and what they leave alone.
 *
 * The API is stubbed. What is under test is the decision about WHICH files an answer applies to,
 * which is the part these own: a rating that reaches the first of a selection and stops is the
 * failure this file exists to catch, and it looks exactly like a working press.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { thing, wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';

import { api, ApiError } from '$lib/api/client';
import { filesGone, libraryChanges } from '$lib/library/changes.svelte';
import { collections } from '$lib/library/collections.svelte';
import { Selection } from '$lib/components/common';
import { typedChoice } from '$lib/components/common/verbs';
import { people } from '$lib/people/people.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { songs } from '$lib/entity/songs.svelte';
import { ratingScale } from '$lib/library/rating.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { AssetActions, FOLLOW_EVERY_MS, type Actionable } from './actions.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() },
	ApiError: class extends Error {
		detail: string | null = null;
		said = false;
		constructor(
			readonly status = 0,
			message = ''
		) {
			super(message);
		}
	}
}));

vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: {
		show: vi.fn(() => 7),
		advance: vi.fn(),
		settle: vi.fn(),
		dismiss: vi.fn(),
		has: vi.fn(() => true)
	}
}));

/* The four stores that own the writes these verbs make.
 *
 * Stubbed at the STORE rather than at `api`, because the question this file asks about them is the
 * store's boundary: was the whole selection handed over in one call, or was the store called once
 * per file? How a store then turns one call into one request (and splits a selection of four
 * thousand into chunks of five hundred) is `bulk.test.ts`'s question and is answered there.
 */
const done = {
	changed: 0,
	skipped: 0,
	reason: null,
	reason_many: null,
	vault_locked: false,
	decision_ids: [] as string[],
	faces: 0
};
vi.mock('$lib/entity/tags.svelte', () => ({ tags: { assign: vi.fn() } }));
vi.mock('$lib/people/people.svelte', () => ({ people: { assign: vi.fn(), filedUnder: vi.fn() } }));
vi.mock('$lib/library/collections.svelte', () => ({ collections: { add: vi.fn() } }));
vi.mock('$lib/library/photo-sets.svelte', () => ({ photoSets: { add: vi.fn() } }));
vi.mock('$lib/entity/songs.svelte', () => ({ songs: { add: vi.fn() } }));

const mocked = vi.mocked(api);
const said = vi.mocked(toasts.show);
const store = {
	tags: vi.mocked(tags),
	people: vi.mocked(people),
	collections: vi.mocked(collections),
	photoSets: vi.mocked(photoSets),
	songs: vi.mocked(songs)
};

/** What the toast said, as the caller handed it over: the opening words and the thing they
    name, as its piece. */
function lastToast(): { message: string; href?: string | null; label?: string } {
	const words = said.mock.calls.at(-1)?.[0] ?? '';
	if (typeof words === 'string') return { message: words, href: undefined, label: undefined };
	const at = words.findLastIndex((one) => typeof one !== 'string');
	const named = words[at] as ToastPiece | undefined;
	return { message: wordsOf(words.slice(0, at)).trimEnd(), href: named?.href, label: named?.text };
}

function file(id: string, overrides: Partial<Actionable> = {}): Actionable {
	return {
		id,
		media_type: 'video',
		favorite: false,
		rating: null,
		concealed: false,
		original_filename: `${id}.mp4`,
		...overrides
	};
}

/** Three files and an `AssetActions` over them, plus what the screen recorded. */
function around(items: Actionable[]) {
	const held = new Map(items.map((one) => [one.id, { ...one }]));
	const written: { id: string; rating?: number | null }[] = [];
	const actions = new AssetActions<Actionable>({
		lookup: (id) => held.get(id),
		selection: new Selection(),
		setState: (id, state) => {
			const one = held.get(id);
			if (one) held.set(id, { ...one, ...state });
			written.push({ id, rating: state.rating });
		}
	});
	return { actions, held, written };
}

beforeEach(() => {
	vi.clearAllMocks();
	store.tags.assign.mockResolvedValue({ ...done, changed: 1 });
	store.people.assign.mockResolvedValue({ ...done, changed: 1, decision_ids: [], faces: 0 });
	store.people.filedUnder.mockResolvedValue({ ...done, changed: 1 });
	store.collections.add.mockResolvedValue({ ...done, changed: 1 });
	store.photoSets.add.mockResolvedValue({ ...done, changed: 1 });
});

/*
 * ONE CALL FOR THE WHOLE SELECTION, per destination, never one per file.
 *
 * The failure this guards is invisible on a small selection and ruinous on a real one: a loop
 * awaiting a request per file turns "add these four hundred to a collection" into four hundred
 * round trips, each one announcing that the library changed. It is also the shape a well-meaning
 * edit reaches for, because a per-file call is the easier thing to write.
 */
describe('every verb that puts files on something', () => {
	it('hands the whole selection over in one call, per thing picked', async () => {
		const { actions } = around([file('a'), file('b'), file('c')]);
		const ids = ['a', 'b', 'c'];

		await actions.tag(ids, [{ id: 't1', name: 'Beach' }]);
		await actions.assign(ids, [{ id: 'p1', name: 'Ada' }]);
		await actions.site(ids, [{ id: 's1', name: 'Discord' }]);
		await actions.collect(ids, [{ id: 'c1', name: 'Best of' }]);
		await actions.photoSet(ids, [{ id: 'ps1', name: 'beach days' }]);

		expect(store.tags.assign.mock.calls).toEqual([[ids, ['t1']]]);
		expect(store.people.assign.mock.calls).toEqual([[ids, ['p1']]]);
		expect(store.people.filedUnder.mock.calls).toEqual([[ids, ['s1']]]);
		expect(store.collections.add.mock.calls).toEqual([['c1', ids]]);
		expect(store.photoSets.add.mock.calls).toEqual([['ps1', ids]]);
	});

	it('says files that could not go in a collection in its own words', async () => {
		const { actions } = around([file('a')]);
		store.collections.add.mockRejectedValueOnce(new ApiError(500, 'Something went wrong.'));
		await actions.collect(['a'], [{ id: 'c1', name: 'Best of' }]);
		expect(lastToast().message).toBe("Sift couldn't add the files to the Collection");
	});

	it('says why files could not go in a collection where the server worded it', async () => {
		const { actions } = around([file('a')]);
		const why = 'Too many requests. Try again in a moment.';
		store.collections.add.mockRejectedValueOnce(
			Object.assign(new ApiError(429, why), { said: true })
		);
		expect(await actions.collect(['a'], [{ id: 'c1', name: 'Best of' }])).toBeNull();
		expect(lastToast().message).toBe(why);
	});

	it('sends one call per destination when several were ticked, still with every id', async () => {
		const { actions } = around([file('a'), file('b')]);

		await actions.collect(
			['a', 'b'],
			[
				{ id: 'c1', name: 'Best of' },
				{ id: 'c2', name: 'Keep' }
			]
		);

		// Two calls because the endpoint takes ONE collection and the items going into it. What
		// matters is that neither of them is per file.
		expect(store.collections.add.mock.calls).toEqual([
			['c1', ['a', 'b']],
			['c2', ['a', 'b']]
		]);
	});
});

/*
 * The sentence afterwards names what it touched, and the name is somewhere to go.
 *
 * "3 files went on 1 tag" would be one wording doing five jobs: it counts the things instead of
 * naming them, and the one part worth a click is not there to click.
 */
describe('what a verb says when it lands', () => {
	it('names a photo set, and links to it', async () => {
		const { actions } = around([file('a')]);
		await actions.photoSet(['a'], [{ id: 'ps1', name: 'beach days' }]);
		expect(lastToast()).toEqual({
			message: 'a.mp4 was added to the Photo Set',
			href: '/photo-sets/ps1',
			label: 'beach days'
		});
	});

	it('counts the files and names the Site', async () => {
		store.people.filedUnder.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a'), file('b')]);
		await actions.site(['a', 'b'], [{ id: 's1', name: 'Discord' }]);
		expect(lastToast()).toEqual({
			message: '2 files were added to the Site',
			href: '/sites/s1',
			label: 'Discord'
		});
	});

	it('names a person bare, with no word in front of the name', async () => {
		store.people.assign.mockResolvedValue({ ...done, changed: 4, faces: 0, decision_ids: [] });
		const { actions } = around([file('a'), file('b'), file('c'), file('d')]);
		await actions.assign(['a', 'b', 'c', 'd'], [{ id: 'p1', name: 'Ada' }]);
		expect(lastToast()).toEqual({
			message: '4 files were added to',
			href: '/people/p1',
			label: 'Ada'
		});
	});

	it.each(['assign', 'tag'] as const)(
		'offers one Undo for %s, which follows the press and names who a typed name is',
		async (verb) => {
			const who = { id: 'x1', name: 'Ada', made: true };
			const wrote = { ...done, changed: 1, faces: 0, decision_ids: ['d1'], person: who, tag: who };
			store.people.assign.mockResolvedValue(wrote);
			store.tags.assign.mockResolvedValue(wrote);
			mocked.post.mockResolvedValue({ undone: true, said: 'Ada is removed too' });
			const undone = vi.fn();
			const { actions } = around([file('a')]);

			await actions[verb](['a'], [typedChoice('ada')], { undone });

			expect(lastToast().label).toBe('Ada');
			said.mock.calls.at(-1)?.[1]?.action?.run();
			await vi.waitFor(() => expect(undone).toHaveBeenCalledOnce());
			expect(mocked.post).toHaveBeenCalledWith('/workbench/decisions/d1/undo', {});
			expect(said.mock.calls.at(-1)?.[0]).toBe('Ada is removed too');
		}
	);

	it('says a file was tagged, not that it went on a tag', async () => {
		const { actions } = around([file('a')]);
		await actions.tag(['a'], [{ id: 't1', name: 'Beach' }]);
		expect(lastToast()).toEqual({
			message: 'a.mp4 was tagged',
			href: '/tags/t1',
			label: 'Beach'
		});
	});

	it('says files went INTO a collection, which is a place rather than a label', async () => {
		store.collections.add.mockResolvedValue({ ...done, changed: 3 });
		const { actions } = around([file('a'), file('b'), file('c')]);
		await actions.collect(['a', 'b', 'c'], [{ id: 'c1', name: 'Best of' }]);
		expect(lastToast()).toEqual({
			message: '3 files were added to the Collection',
			href: '/collections/c1',
			label: 'Best of'
		});
	});

	it('names and links each destination when several were picked', async () => {
		// Each Photo Set took all three: a file on both is still one file.
		store.photoSets.add.mockResolvedValue({ ...done, changed: 3 });
		const { actions } = around([file('a'), file('b'), file('c')]);

		await actions.photoSet(
			['a', 'b', 'c'],
			[
				{ id: 'ps1', name: 'beach days' },
				{ id: 'ps2', name: 'Summer' }
			]
		);

		expect(said.mock.calls.at(-1)?.[0]).toEqual([
			'3 files were added to the Photo Sets ',
			{ text: 'beach days', kind: 'photo_set', id: 'ps1', href: '/photo-sets/ps1' },
			' and ',
			{ text: 'Summer', kind: 'photo_set', id: 'ps2', href: '/photo-sets/ps2' }
		]);
	});

	it('names the first three destinations and opens the rest from their count', async () => {
		const { actions } = around([file('a')]);
		const sets = ['one', 'two', 'three', 'four', 'five'].map((name) => ({ id: name, name }));

		await actions.photoSet(['a'], sets);

		expect(wordsOf(said.mock.calls.at(-1)?.[0] ?? '')).toBe(
			'a.mp4 was added to the Photo Sets one, two, three and 2 more'
		);
		const more = said.mock.calls.at(-1)?.[0].at(-1) as ToastPiece;
		expect(more.rest?.filter((one) => one.id).map((one) => [one.text, one.href])).toEqual([
			['four', '/photo-sets/four'],
			['five', '/photo-sets/five']
		]);
		expect(wordsOf(more.rest ?? [])).toBe(', four and five');
	});

	it('links the one file, and says no name for a locked tile or one of several', async () => {
		const { actions } = around([file('a'), file('b', { concealed: true })]);
		const beach = [{ id: 't1', name: 'Beach' }];
		await actions.tag(['a'], beach);
		expect(said.mock.calls[0][0][0]).toEqual(thing('asset', 'a', 'a.mp4'));
		await actions.tag(['b'], beach);
		expect(lastToast().message).toBe('The file was tagged');
		// An answer from before the server named it.
		store.tags.assign.mockResolvedValue({ ...done, changed: 1, skipped: 1 });
		await actions.tag(['a', 'b'], beach);
		expect(wordsOf(said.mock.calls[2][0])).toBe('One file was tagged Beach');
	});

	it.each(['tag', 'assign', 'site', 'collect', 'photoSet', 'song'] as const)(
		'names the one of several that landed, as the server says it (%s)',
		async (verb) => {
			const answer = { ...done, changed: 1, skipped: 1, only: { id: 'b', name: 'b.mp4' } };
			for (const one of [store.tags.assign, store.people.assign, store.people.filedUnder])
				one.mockResolvedValue(answer);
			for (const one of [store.collections.add, store.photoSets.add, store.songs.add])
				one.mockResolvedValue(answer);
			const { actions } = around([file('a'), file('b')]);

			await actions[verb](['a', 'b'], [{ id: 'x1', name: 'Beach' }]);

			expect(said.mock.calls[0][0][0]).toEqual(thing('asset', 'b', 'b.mp4'));
		}
	);

	it.each([
		['tag', 'Already tagged Beach'],
		['assign', 'Already on Beach'],
		['site', 'Already filed under the Site Beach'],
		['collect', 'Already in the Collection Beach'],
		['photoSet', 'Already in the Photo Set Beach'],
		['song', 'Already on the song Beach']
	] as const)(
		'says what was there already, by the count the server changed (%s)',
		async (verb, all) => {
			const stores = [store.tags.assign, store.people.assign, store.people.filedUnder];
			const more = [store.collections.add, store.photoSets.add, store.songs.add];
			const answers = (answer: typeof done & { only?: { id: string; name: string } }) => {
				for (const one of stores) one.mockResolvedValue(answer);
				for (const one of more) one.mockResolvedValue(answer);
			};
			const { actions } = around(['a', 'b', 'c'].map((id) => file(id)));
			const beach = [{ id: 'x1', name: 'Beach' }];

			// Of three files picked, the server changed one, then two, then none, then could reach none.
			answers({ ...done, changed: 1, only: { id: 'b', name: 'b.mp4' } });
			await actions[verb](['a', 'b', 'c'], beach);
			expect(said.mock.calls[0][0][0]).toEqual(thing('asset', 'b', 'b.mp4'));
			answers({ ...done, changed: 2 });
			await actions[verb](['a', 'b', 'c'], beach);
			expect(wordsOf(said.mock.calls[1][0])).toMatch(/^2 files were /);
			answers(done);
			await actions[verb](['a', 'b', 'c'], beach);
			expect(wordsOf(said.mock.calls[2][0])).toBe(all);
			answers({ ...done, skipped: 3 });
			await actions[verb](['a', 'b', 'c'], beach);
			expect(said).toHaveBeenCalledTimes(4);
			expect(wordsOf(said.mock.calls[3][0])).toMatch(/couldn't be included/);
		}
	);

	it('counts what actually landed, not what was asked for', async () => {
		store.tags.assign.mockResolvedValue({ ...done, changed: 2, skipped: 1 });
		const { actions } = around([file('a'), file('b'), file('c')]);

		await actions.tag(['a', 'b', 'c'], [{ id: 't1', name: 'Beach' }]);

		// The success line and the one about what was left out have to agree, or the app is
		// contradicting itself in two lines and somebody is left counting.
		expect(wordsOf(said.mock.calls[0][0])).toBe('2 files were tagged Beach');
	});
});

/*
 * A WRITE FROM THE MENU'S PICKER: it answers with what the server said, and it can be told to leave
 * the selection alone.
 *
 * The flyout stays up after a right press, and the next pick is over the SAME files. Clearing the
 * selection when the write finishes is right for the bar's sheets, which are done, and wrong here:
 * the flyout would be left standing over a selection that was gone. And a write that answered
 * nothing would leave the picker's tick moved after a refusal.
 */
describe('a write made from the picker', () => {
	const writes = [
		[
			'tag',
			(a: AssetActions<Actionable>, keep: boolean) =>
				a.tag(['a', 'b'], [{ id: 't1', name: 'Beach' }], { keepSelection: keep })
		],
		[
			'assign',
			(a: AssetActions<Actionable>, keep: boolean) =>
				a.assign(['a', 'b'], [{ id: 'p1', name: 'Ada' }], { keepSelection: keep })
		],
		[
			'site',
			(a: AssetActions<Actionable>, keep: boolean) =>
				a.site(['a', 'b'], [{ id: 's1', name: 'Discord' }], { keepSelection: keep })
		],
		[
			'collect',
			(a: AssetActions<Actionable>, keep: boolean) =>
				a.collect(['a', 'b'], [{ id: 'c1', name: 'Best of' }], { keepSelection: keep })
		],
		[
			'photoSet',
			(a: AssetActions<Actionable>, keep: boolean) =>
				a.photoSet(['a', 'b'], [{ id: 'ps1', name: 'beach days' }], { keepSelection: keep })
		]
	] as const;

	function held(): { actions: AssetActions<Actionable>; selection: Selection } {
		const selection = new Selection();
		selection.pick('a', { shiftKey: false }, ['a', 'b']);
		selection.pick('b', { shiftKey: false }, ['a', 'b']);
		const items = new Map([file('a'), file('b')].map((one) => [one.id, one]));
		const actions = new AssetActions<Actionable>({ lookup: (id) => items.get(id), selection });
		return { actions, selection };
	}

	it.each(writes)('%s keeps the selection when the picker asks', async (_, write) => {
		const { actions, selection } = held();
		await write(actions, true);
		expect(selection.count).toBe(2);
	});

	it.each(writes)('%s still clears it for everybody else', async (_, write) => {
		const { actions, selection } = held();
		await write(actions, false);
		expect(selection.count).toBe(0);
	});

	it("answers with the server's own count of what it left out", async () => {
		store.tags.assign.mockResolvedValue({ ...done, changed: 0, skipped: 2 });
		const { actions } = held();

		const answer = await actions.tag(['a', 'b'], [{ id: 't1', name: 'Beach' }], {
			keepSelection: true
		});

		expect(answer?.skipped).toBe(2);
	});

	it('answers nothing for a write that failed outright', async () => {
		store.collections.add.mockRejectedValue(new Error('refused'));
		const { actions } = held();

		expect(await actions.collect(['a', 'b'], [{ id: 'c1', name: 'Best of' }])).toBeNull();
	});
});

/*
 * THE FOUR OPINIONS, EACH IN ONE REQUEST.
 *
 * The heart, the stars, the pin and the vault go as one request for the selection, not one PER FILE
 * awaited one after another: a selection of a hundred and thirty-four would be a hundred and
 * thirty-four round trips, and a failure part-way would leave it half written with nothing on
 * screen saying which half. They answer `BulkWriteDone`, like every other write over a selection,
 * and what is asserted here is the address, the body and what a partial answer does to the rows,
 * never a count of requests for its own sake.
 */
describe('a rating set from the bar', () => {
	it('reaches every file picked in ONE request, and only those', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a'), file('b'), file('c')]);

		await actions.rate(['a', 'b'], 4);

		expect(mocked.post.mock.calls).toEqual([
			['/assets/rating', { body: { asset_ids: ['a', 'b'], rating: 4 } }]
		]);
		// The third file was never named. A bulk action that reaches something outside the selection
		// is worse than one that misses part of it: nothing on screen said it was included.
		expect(mocked.put).not.toHaveBeenCalled();
	});

	it('counts the files the server changed, and names the one that was not so', async () => {
		const { actions } = around([file('a', { favorite: true, rating: 4 }), file('b'), file('c')]);
		const three = ['a', 'b', 'c'];

		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		await actions.rate(three, 4);
		expect(lastToast().message).toMatch(/2 files$/);

		mocked.post.mockResolvedValue({ ...done, changed: 1 });
		await actions.favorite(['a', 'b']);
		expect(said.mock.calls[1][0]).toEqual(['Favorited ', thing('asset', 'b', 'b.mp4')]);
	});

	it('says so where every file had that rating already', async () => {
		mocked.post.mockResolvedValue(done);
		const { actions } = around([file('a', { rating: 6 }), file('b', { rating: 6 })]);
		await actions.rate(['a', 'b'], 6);
		expect(lastToast().message).toBe('Already rated 3 stars');
		await actions.rate(['a', 'b'], null);
		expect(lastToast().message).toBe('No rating to clear');
		// A single file's own tile shows it.
		await actions.rate(['a'], 6);
		expect(said).toHaveBeenCalledTimes(2);
	});

	it('names the one file a move took, where the others are named as left', async () => {
		const left = [{ asset_id: 'a', name: 'a.mp4' }];
		mocked.post.mockResolvedValue({ ...done, changed: 1, skipped: 1, queued: 0, left });
		const { actions } = around([file('a'), file('b')]);

		await actions.move(['a', 'b'], 'fo1', null, 'Holiday');

		expect(said.mock.calls[0][0]).toContainEqual(thing('asset', 'b', 'b.mp4'));
	});

	it('says one star in the singular', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a'), file('b')]);

		await actions.rate(['a', 'b'], 2);
		expect(lastToast().message).toBe('Gave 1 star to 2 files');

		await actions.rate(['a', 'b'], 4);
		expect(lastToast().message).toBe('Gave 2 stars to 2 files');

		ratingScale.stars = 10;
		await actions.rate(['a', 'b'], 7);
		expect(lastToast().message).toBe('Gave 7 stars to 2 files');
		await actions.rate(['a', 'b'], null);
		expect(lastToast().message).toBe('Cleared the rating on 2 files');
		ratingScale.stars = 5;
	});

	it('sends the value that was chosen, not a nudge from what each file had', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a', { rating: 5 }), file('b', { rating: 1 })]);

		await actions.rate(['a', 'b'], 2);

		expect(mocked.post.mock.calls[0][1]).toEqual({
			body: { asset_ids: ['a', 'b'], rating: 2 }
		});
	});

	it('puts every row back when the server could not do all of it', async () => {
		/* A partial answer says HOW MANY were left out and never WHICH, by design, so the rows
		 * this can be sure of are the ones it started with, and the wall re-reads. A half-rated
		 * selection with nothing on screen saying so is the failure this file exists to catch. */
		mocked.post.mockResolvedValue({ ...done, changed: 1, skipped: 1, reason: 'nope' });
		const { actions, held } = around([file('a', { rating: 1 }), file('b', { rating: 1 })]);

		await actions.rate(['a', 'b'], 3);

		expect(held.get('a')?.rating).toBe(1);
		expect(held.get('b')?.rating).toBe(1);
		expect(said.mock.calls.at(-1)?.[0]).toContain("couldn't be included");
	});
});

describe('the heart from the bar', () => {
	it('hearts the whole selection in ONE request, to one target state', async () => {
		/* One state for the set: if any of them is not yet a favorite, the press makes them all
		 * favorites. Toggling each into whatever it was not does nothing useful on the common
		 * press. */
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions, held } = around([file('a', { favorite: true }), file('b')]);

		await actions.favorite(['a', 'b']);

		expect(mocked.post.mock.calls).toEqual([
			['/assets/favorite', { body: { asset_ids: ['a', 'b'], favorite: true } }]
		]);
		expect(held.get('b')?.favorite).toBe(true);
	});

	it('puts every heart back when the server could not do all of it', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 1, skipped: 1, reason: 'nope' });
		const { actions, held } = around([file('a'), file('b')]);

		await actions.favorite(['a', 'b']);

		expect(held.get('a')?.favorite).toBe(false);
		expect(held.get('b')?.favorite).toBe(false);
		expect(said.mock.calls.at(-1)?.[0]).toContain("couldn't be included");
	});
});

describe('the pin from the bar', () => {
	it('pins the whole selection in ONE request', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a'), file('b')]);

		await actions.pin(['a', 'b'], true);

		expect(mocked.post.mock.calls).toEqual([
			['/assets/pin', { body: { asset_ids: ['a', 'b'], pinned: true } }]
		]);
	});

	it('puts every row back when the server could not do all of it', async () => {
		// All or nothing on the screen, exactly as the entity walls are: a wall showing three of
		// five pinned after one press is a wall nobody can reason about.
		mocked.post.mockResolvedValue({ ...done, changed: 1, skipped: 1, reason: 'nope' });
		const { actions, held } = around([file('a', { pinned: true }), file('b')]);

		await actions.pin(['a', 'b'], false);

		expect(held.get('a')?.pinned).toBe(true);
		expect(held.get('b')?.pinned).toBe(false);
	});
});

describe('hiding from the bar', () => {
	it('hides the whole selection in ONE request', async () => {
		mocked.post.mockResolvedValue({ ...done, changed: 2 });
		const { actions } = around([file('a'), file('b')]);

		await actions.hide(['a', 'b'], true);

		expect(mocked.post.mock.calls).toEqual([
			['/assets/vault', { body: { asset_ids: ['a', 'b'], vault: true } }]
		]);
		expect(mocked.put).not.toHaveBeenCalled();
	});

	it('tells every wall the files left at the press, before the answer', async () => {
		let answer: (value: unknown) => void = () => undefined;
		mocked.post.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		const { actions } = around([file('a')]);
		const before = filesGone.generation;

		const pressed = actions.hide(['a'], true);

		expect(filesGone.generation).toBe(before + 1);
		expect(filesGone.last).toEqual(['a']);
		answer({ ...done, changed: 1 });
		await pressed;
	});

	it('has every wall read again when the hide fails', async () => {
		mocked.post.mockRejectedValue(new Error('down'));
		const { actions } = around([file('a')]);
		const before = libraryChanges.generation;

		await actions.hide(['a'], true);

		expect(libraryChanges.generation).toBe(before + 1);
	});
});

describe('a move from the bar', () => {
	it('sends every file to the one destination that was chosen, in one request', async () => {
		mocked.post.mockResolvedValue({ changed: 2, skipped: 0 });
		const { actions } = around([file('a'), file('b')]);

		await actions.move(['a', 'b'], 'folder-1');

		expect(mocked.post.mock.calls).toEqual([
			['/assets/move', { body: { asset_ids: ['a', 'b'], folder_id: 'folder-1' } }]
		]);
	});

	it('does nothing at all without a destination', async () => {
		const { actions } = around([file('a')]);
		await actions.move(['a'], '');
		expect(mocked.post).not.toHaveBeenCalled();
	});
});

describe('removing files', () => {
	function wall(items: Actionable[]) {
		const forget = vi.fn();
		const refresh = vi.fn();
		const actions = new AssetActions<Actionable>({
			lookup: (id) => items.find((one) => one.id === id),
			selection: new Selection(),
			forget,
			refresh
		});
		return { actions, forget, refresh };
	}

	it('takes the rows off at the press, before the server has answered', async () => {
		let answer: (value: unknown) => void = () => {};
		mocked.post.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)) as never);
		const { actions, forget, refresh } = wall([file('a'), file('b')]);
		const removing = actions.remove(['a', 'b'], 'sift');
		expect(forget.mock.calls.map((call) => call[0])).toEqual(['a', 'b']);
		expect(filesGone.last).toEqual(['a', 'b']);
		answer({ ...done, changed: 2 });
		await removing;
		expect(refresh).not.toHaveBeenCalled();
	});

	it('puts a refused file back: the rows are read again, every wall told', async () => {
		const told = vi.spyOn(libraryChanges, 'changed');
		mocked.post.mockRejectedValueOnce(new Error('down'));
		const whole = wall([file('a')]);
		await whole.actions.remove(['a'], 'sift');
		expect(whole.refresh).toHaveBeenCalledTimes(1);
		expect(told).toHaveBeenCalledTimes(1);

		mocked.post.mockResolvedValueOnce({ ...done, changed: 1, skipped: 1 } as never);
		const part = wall([file('a'), file('b')]);
		await part.actions.remove(['a', 'b'], 'sift');
		expect(part.refresh).toHaveBeenCalledTimes(1);
		expect(told).toHaveBeenCalledTimes(2);
		told.mockRestore();
	});

	it('says how many moved and how many were open, beside what went', async () => {
		mocked.post.mockResolvedValueOnce({
			...done,
			changed: 3,
			skipped: 3,
			moved: 2,
			in_use: 1
		} as never);
		const { actions } = wall([file('a')]);
		await actions.remove(['a', 'b', 'c', 'd', 'e', 'f'], 'disk');
		expect(lastToast().message).toBe(
			"Sift couldn't find 2 files in their folders. The next scan looks for them again. One file is open in another program, so Sift didn't remove it."
		);
	});

	it('sends a selection over five hundred as ONE delete, followed by ONE counting toast', async () => {
		vi.useFakeTimers();
		try {
			const ids = Array.from({ length: 600 }, (_, n) => `f${n}`);
			mocked.post
				.mockResolvedValueOnce({ ...done, job_id: 'job1' } as never)
				.mockResolvedValueOnce({ state: 'running', progress: 0.5, gone: ['f0', 'f1'] } as never)
				.mockResolvedValueOnce({
					state: 'done',
					progress: 1,
					note: "Deleted 599 files from disk. 1 file couldn't be included.",
					gone: ids.slice(2, 599)
				} as never);
			const { actions, forget } = wall([file('f0')]);
			await actions.remove(ids, 'disk');
			expect(mocked.post).toHaveBeenCalledTimes(1);
			expect(mocked.post.mock.calls[0][1]).toEqual({ body: { asset_ids: ids, mode: 'disk' } });
			expect(said).toHaveBeenCalledTimes(1);
			expect(said.mock.calls[0][0]).toBe('Deleting 0 of 600 files');
			expect(forget).toHaveBeenCalledTimes(600);

			await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
			expect(filesGone.last).toEqual(['f0', 'f1']);
			expect(vi.mocked(toasts.advance)).toHaveBeenLastCalledWith(
				7,
				{ value: 300, max: 600 },
				'Deleting 300 of 600 files'
			);
			// What it asks after is only what has not gone yet.
			expect(mocked.post.mock.calls[1][1]).toEqual({
				body: { job_id: 'job1', asset_ids: ids }
			});

			await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
			expect(mocked.post.mock.calls[2][1]).toEqual({
				body: { job_id: 'job1', asset_ids: ids.slice(2) }
			});
			expect(filesGone.last).toHaveLength(597);
			expect(filesGone.last).not.toContain('f599');
			expect(vi.mocked(toasts.settle)).toHaveBeenCalledWith(
				7,
				"Deleted 599 files from disk. 1 file couldn't be included.",
				'error'
			);
			expect(said).toHaveBeenCalledTimes(1);
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('a delete handed to a task', () => {
	const wall = () =>
		new AssetActions<Actionable>({
			lookup: () => undefined,
			selection: new Selection(),
			forget: vi.fn(),
			refresh: vi.fn()
		});
	const many = (from: number) => Array.from({ length: 30 }, (_, n) => `g${from + n}`);
	const toastOptions = () => said.mock.calls[0][1] as { close: { run: () => void } };

	beforeEach(() => vi.useFakeTimers());
	afterEach(() => vi.useRealTimers());

	it('counts a second batch pressed meanwhile under the same toast', async () => {
		mocked.post
			.mockResolvedValueOnce({ ...done, job_id: 'one' } as never)
			.mockResolvedValueOnce({ ...done, job_id: 'two' } as never);
		await wall().remove(many(0), 'disk');
		await wall().remove(many(100), 'disk');
		expect(said).toHaveBeenCalledTimes(1);
		expect(vi.mocked(toasts.advance)).toHaveBeenLastCalledWith(
			7,
			{ value: 0, max: 60 },
			'Deleting 0 of 60 files'
		);
		mocked.post
			.mockResolvedValueOnce({ state: 'done', progress: 1, gone: many(0) } as never)
			.mockResolvedValueOnce({ state: 'done', progress: 1, gone: many(100) } as never);
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(vi.mocked(toasts.settle)).toHaveBeenCalledWith(7, 'Deleting 60 of 60 files', 'info');
	});

	it('says it is paused, and how far it got, until it goes on', async () => {
		mocked.post
			.mockResolvedValueOnce({ ...done, job_id: 'one' } as never)
			.mockResolvedValueOnce({ state: 'paused', progress: 0.5, gone: [] } as never)
			.mockResolvedValueOnce({ state: 'running', progress: 0.5, gone: [] } as never);
		await wall().remove(many(0), 'disk');
		const words = () => vi.mocked(toasts.advance).mock.lastCall?.[2];
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(words()).toBe('Paused after deleting 15 of 30 files');
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(words()).toBe('Deleting 15 of 30 files');
		mocked.post.mockResolvedValueOnce({ state: 'done', progress: 1, gone: many(0) } as never);
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
	});

	it('stops the task from the x, and says where it stopped', async () => {
		mocked.post.mockResolvedValueOnce({ ...done, job_id: 'one' } as never);
		await wall().remove(many(0), 'disk');
		toastOptions().close.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(mocked.post).toHaveBeenLastCalledWith('/jobs/one/cancel');

		mocked.post.mockResolvedValueOnce({
			state: 'canceled',
			progress: 0.5,
			gone: many(0).slice(0, 15)
		} as never);
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(vi.mocked(toasts.settle)).toHaveBeenCalledWith(
			7,
			'Canceled after deleting 15 of 30 files',
			'error'
		);
	});

	it('puts back what the task did not take, said again when the toast was dismissed', async () => {
		const told = vi.spyOn(libraryChanges, 'changed');
		mocked.post.mockResolvedValueOnce({ ...done, job_id: 'one' } as never);
		await wall().remove(many(0), 'sift');
		vi.mocked(toasts.has).mockReturnValueOnce(false);
		mocked.post.mockResolvedValueOnce({
			state: 'done',
			progress: 1,
			gone: many(0).slice(2)
		} as never);
		await vi.advanceTimersByTimeAsync(FOLLOW_EVERY_MS);
		expect(told).toHaveBeenCalled();
		expect(vi.mocked(toasts.settle)).not.toHaveBeenCalled();
		expect(said).toHaveBeenLastCalledWith("2 files weren't removed and are back where they were", {
			tone: 'error'
		});
		told.mockRestore();
	});
});
