/* Asking for a history, and taking one of its events back. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	historyOfAsset,
	historyOfCollection,
	historyOfPerson,
	historyOfPhotoSet,
	historyOfSite,
	historyOfTag,
	undoAt
} from '$lib/api/history';
import type { HistoryEvent } from '$lib/components/common/history';
import { wordsOf } from '$lib/components/common/toast-pieces';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn() }
}));

const mocked = vi.mocked(api);

beforeEach(() => {
	vi.clearAllMocks();
	mocked.get.mockResolvedValue([]);
	mocked.post.mockResolvedValue(undefined);
});

function event(over: Partial<HistoryEvent> = {}): HistoryEvent {
	return {
		at: 1757000000,
		actor: 'somebody',
		actor_name: null,
		kind: 'moved',
		what: 'Moved to clips.',
		undo: null,
		reversed: false,
		pieces: [],
		means: '',
		detail: [],
		via: null,
		how: null,
		receipt: null,
		since: null,
		away: null,
		more: '',
		more_pieces: [],
		press: null,
		files: null,
		...over
	};
}

describe('the address', () => {
	it('is the file own history, with the id escaped', () => {
		// An id is minted by Sift and has nothing in it to escape today.
		void historyOfAsset('01HX/0');

		expect(mocked.get).toHaveBeenCalledWith('/assets/01HX%2F0/history', {
			query: { limit: undefined }
		});
	});

	it('asks for a number of events only when the caller said one', () => {
		// Left out, the server answers with its own default.
		void historyOfAsset('a1', { limit: 10 });

		expect(mocked.get).toHaveBeenCalledWith('/assets/a1/history', { query: { limit: 10 } });
	});
});

describe('the answer', () => {
	it('is the wire shape, unchanged', async () => {
		// Every sentence in a history is written by the server in the app own voice, so there is
		// nothing here to translate, and a mapping layer would be the second vocabulary the
		// sentences exist to avoid.
		const sent = [
			{
				at: 1757000000,
				actor: 'sift',
				actor_name: 'Sift',
				kind: 'added',
				what: 'Added to the library.',
				undo: null,
				reversed: false
			}
		];
		mocked.get.mockResolvedValue({ items: sent, total: 1 });

		expect(await historyOfAsset('a1')).toEqual({ items: sent, total: 1 });
	});
});

describe('the other subjects', () => {
	it("ask at a person's own address", () => {
		void historyOfPerson('01HX/0', { limit: 3 });

		expect(mocked.get).toHaveBeenCalledWith('/people/01HX%2F0/history', { query: { limit: 3 } });
	});

	/* The escaping rule holds on every address here: the file's first case proves it. */
});

describe('taking an event back', () => {
	const line = event({ what: 'You moved a.mp4 to clips.' });

	it('sends each kind of act through the door that recorded it, and says which was undone', async () => {
		const decision = { undone: true, put_back: 1, of: 1, said: null, pieces: [] };
		for (const [kind, door, answer] of [
			['move', '/moves/r%2F1/undo', undefined],
			['tag_rename', '/tags/renames/r%2F1/undo', undefined],
			['photo_set_change', '/photo-sets/changes/r%2F1/undo', undefined],
			['recognized_run', '/ledger/r%2F1/undo-run', { undone: 1200, of: 1200 }],
			['decision', '/workbench/decisions/r%2F1/undo', decision]
		] as const) {
			mocked.post.mockResolvedValueOnce(answer);

			const said = await undoAt({ kind, id: 'r/1' }, line);

			expect(mocked.post, kind).toHaveBeenLastCalledWith(door, {});
			expect(wordsOf(said), kind).toBe('Undone: You moved a.mp4 to clips.');
		}
	});

	it('says how long a file a rule had moved stays put back', async () => {
		mocked.post.mockResolvedValueOnce({ said: 'The file is back, and stays there.' });
		expect(await undoAt({ kind: 'move', id: 'm1' }, line)).toBe(
			'The file is back, and stays there.'
		);
	});

	it("says how many of a run's matches went back, and how many could not", async () => {
		mocked.post.mockResolvedValueOnce({ undone: 2, of: 5 });
		expect(await undoAt({ kind: 'recognized_run', id: 'r3' }, line)).toBe(
			"2 of 5 undone. 3 couldn't be undone"
		);
	});

	it("hands on a Photo Set's words for what it could not put back", async () => {
		const said =
			'Put 1 of the 2 files back. The others were deleted since, or are already in the Photo Set.';
		mocked.post.mockResolvedValueOnce({ put_back: 1, of: 2, said });

		expect(await undoAt({ kind: 'photo_set_change', id: 'p1' }, line)).toBe(said);
	});

	it("and a decision's words for why nothing went back, as pieces where it names something", async () => {
		const said = 'The person was deleted after this change, so Sift has nobody to put back.';
		const answer = { undone: false, put_back: 0, of: 1, said, pieces: [] as unknown[] };
		mocked.post.mockResolvedValueOnce(answer);
		expect(await undoAt({ kind: 'decision', id: 'd1' }, line)).toBe(said);

		const pieces = [{ text: 'Sift kept ' }, { text: 'the garden', kind: 'photo_set', id: 's1' }];
		mocked.post.mockResolvedValueOnce({ ...answer, pieces });
		expect(await undoAt({ kind: 'decision', id: 'd1' }, line)).toBe(pieces);
	});

	it('never says a decision was undone where nothing went back', async () => {
		mocked.post.mockResolvedValueOnce({
			undone: false,
			put_back: 0,
			of: 1,
			said: null,
			pieces: []
		});

		expect(await undoAt({ kind: 'decision', id: 'd1' }, line)).toBe(
			'There was nothing left to undo'
		);
	});
});

describe('the four addresses beside a person', () => {
	it('are each that entity own history, with the id escaped', () => {
		// Written here and nowhere else, which is what makes this the only place a wrong one can be
		// caught, and a wrong address reaches somebody as an empty panel with no error on it.
		void historyOfSite('pf/1');
		void historyOfTag('t/1');
		void historyOfCollection('c/1');
		void historyOfPhotoSet('s/1');

		expect(mocked.get.mock.calls.map((call) => call[0])).toEqual([
			'/sites/pf%2F1/history',
			'/tags/t%2F1/history',
			'/collections/c%2F1/history',
			'/photo-sets/s%2F1/history'
		]);
	});

	it('ask for a page only where the caller said which', () => {
		void historyOfTag('t1', { offset: 50, limit: 10 });
		void historyOfCollection('c1');

		expect(mocked.get.mock.calls.map((call) => call[1])).toEqual([
			{ query: { offset: 50, limit: 10 } },
			{ query: {} }
		]);
	});
});
