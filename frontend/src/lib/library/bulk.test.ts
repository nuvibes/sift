import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { faultSaid } from '$lib/api/fault';
import {
	announceDropped,
	announceKept,
	announceSkipped,
	type DeleteDone,
	mergeBulk,
	reasonFor,
	type BulkWriteDone,
	overChunks
} from '$lib/library/bulk';

import { wordsOf } from '$lib/components/common/toast-pieces';
import type { FilesAdded } from './files-added';

/* What a write over a selection left out, said once for the whole application. */

const shown = vi.hoisted(() => vi.fn());
const ask = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: shown } }));
vi.mock('$lib/shell/vault.svelte', () => ({ vaultPrompt: { ask } }));

function lastToast(): {
	message: string;
	tone?: string;
	icon?: string;
	action?: { label: string; run: () => void };
} {
	const call = shown.mock.calls.at(-1) ?? [];
	return { message: String(call[0] ?? ''), ...(call[1] ?? {}) };
}

const done = (over: Partial<FilesAdded> = {}): FilesAdded => ({
	changed: 0,
	skipped: 0,
	reason: null,
	reason_many: null,
	vault_locked: false,
	...over
});

beforeEach(() => {
	shown.mockReset();
	ask.mockReset();
});

describe('saying what a drop on one thing did', () => {
	const said = { added: 'Added 2 files', already: 'Already in Harbor' };
	const messages = () => shown.mock.calls.map((call) => String(call[0]));

	it.each([
		[
			'some landed',
			{ changed: 2, skipped: 1 },
			['Added 2 files', "One file couldn't be included."]
		],
		['all were there', { changed: 0, skipped: 0 }, ['Already in Harbor']],
		[
			'one was there, two out of reach',
			{ changed: 0, skipped: 2 },
			['Already in Harbor', "2 files couldn't be included."]
		],
		['none could be reached', { changed: 0, skipped: 3 }, ["3 files couldn't be included."]]
	])('%s', (_, answer, expected) => {
		announceDropped(done(answer), 3, said);
		expect(messages()).toEqual(expected);
	});
});

describe('saying what a bulk write left out', () => {
	it('says nothing at all when nothing was left out', () => {
		announceSkipped(done({ changed: 3 }));

		expect(shown).not.toHaveBeenCalled();
	});

	it('offers to unlock, and a padlock, when the vault is what stopped it', () => {
		announceSkipped(
			done({ changed: 2, skipped: 1, reason: "It's in Hidden.", vault_locked: true })
		);

		const toast = lastToast();
		expect(toast.message).toBe("One file couldn't be included. It's in Hidden.");
		expect(toast.icon).toBe('lock');
		expect(toast.action?.label).toBe('Unlock');
		toast.action?.run();
		expect(ask).toHaveBeenCalled();
	});

	it('offers NOTHING when unlocking would not change the answer', () => {
		/* The direction that matters. A file that is simply not there is not a lock, and a
		   button promising to fix it is a button that fixes nothing. */
		announceSkipped(
			done({
				changed: 2,
				skipped: 1,
				reason: "Sift couldn't find the file."
			})
		);

		expect(lastToast().action).toBeUndefined();
		expect(lastToast().icon).toBeUndefined();
	});

	it('is red only when nothing landed at all', () => {
		announceSkipped(done({ changed: 2, skipped: 1, reason: 'why' }));
		expect(lastToast().tone).toBe('info');

		announceSkipped(done({ changed: 0, skipped: 1, reason: 'why' }));
		expect(lastToast().tone).toBe('error');
	});

	it('counts in the words of the screen it is on', () => {
		announceSkipped(done({ skipped: 2, reason: 'why' }), 'picture');

		expect(lastToast().message).toBe("2 pictures couldn't be included. why");
	});

	it('does not trail a space when there is no reason to give', () => {
		announceSkipped(done({ skipped: 1 }));

		expect(lastToast().message).toBe("One file couldn't be included.");
	});
});

describe('naming what a write left out', () => {
	const words = () => wordsOf(shown.mock.calls.at(-1)?.[0]);
	const kept = (id: string, why: DeleteDone['left'][number]['why']) => ({
		asset_id: id,
		name: `${id}.mp4`,
		why
	});
	const deleted = (over: Partial<DeleteDone>): DeleteDone => ({
		...done(),
		moved: 0,
		in_use: 0,
		in_use_by_sift: false,
		other_reason: null,
		other_reason_many: null,
		extra_copies: 0,
		left: [],
		job_id: null,
		...over
	});

	it('names and links the one file, and counts it where it may not be named', () => {
		announceSkipped({ ...done({ skipped: 1 }), left: [kept('a', 'other')] });
		expect(shown.mock.calls.at(-1)?.[0][0]).toEqual({ text: 'a.mp4', kind: 'asset', id: 'a' });
		expect(words()).toBe("a.mp4 couldn't be included.");

		announceSkipped({ ...done({ skipped: 3 }), left: [kept('a', 'other')] });
		expect(words()).toBe("a.mp4 and 2 more couldn't be included.");
	});

	it('says each kind of refusal of a delete about its own files, with why', () => {
		announceKept(
			deleted({
				skipped: 6,
				moved: 1,
				in_use: 3,
				other_reason: 'one why',
				other_reason_many: 'Those are in a ZIP file.',
				left: [
					kept('a', 'moved'),
					kept('b', 'in_use'),
					kept('c', 'in_use'),
					kept('d', 'in_use'),
					kept('e', 'other'),
					kept('f', 'other')
				]
			})
		);
		expect(words()).toBe(
			"Sift couldn't find a.mp4 in its folder. The next scan looks for it again. " +
				"b.mp4 and 2 more are open in another program, so Sift didn't remove them. " +
				"e.mp4 and f.mp4 couldn't be removed. Those are in a ZIP file."
		);
	});

	it('blames no other program for files Sift itself has open', () => {
		announceKept(deleted({ skipped: 2, in_use: 2, in_use_by_sift: true }));
		expect(words()).toBe(
			"2 files are open in Sift, for a task or a player, so Sift didn't remove them. " +
				'Try again in a moment.'
		);
		announceKept(deleted({ skipped: 1, in_use: 1, in_use_by_sift: true }));
		expect(words()).toBe(
			"One file is open in Sift, for a task or a player, so Sift didn't remove it. " +
				'Try again in a moment.'
		);
	});

	it('offers Unlock where one of several reasons is the vault', () => {
		announceKept(
			deleted({ skipped: 2, moved: 1, vault_locked: true, other_reason: 'It is in Hidden.' })
		);
		expect(words()).toBe(
			"Sift couldn't find one file in its folder. The next scan looks for it again. " +
				"One file couldn't be removed. It is in Hidden."
		);
		expect(lastToast().action?.label).toBe('Unlock');
	});
});

describe('folding several answers about one selection', () => {
	it('adds up what changed and does NOT add up what was skipped', () => {
		/* Adding a selection to three collections is three calls about the SAME files, so all
		   three skip the same one. */
		const folded = mergeBulk([
			done({ changed: 2, skipped: 1, reason: 'in Hidden', vault_locked: true }),
			done({ changed: 2, skipped: 1, reason: 'in Hidden', vault_locked: true }),
			done({ changed: 2, skipped: 1, reason: 'in Hidden', vault_locked: true })
		]);

		expect(folded).toEqual({
			changed: 6,
			skipped: 1,
			reason: 'in Hidden',
			reason_many: null,
			vault_locked: true
		});
	});

	it('names the one file only while every call that added one added that one', () => {
		const [a, b] = ['a', 'b'].map((id) => done({ changed: 1, only: { id, name: `${id}.mp4` } }));
		const none = done({ skipped: 1, only: null });
		expect(mergeBulk([a, none, a]).only).toEqual({ id: 'a', name: 'a.mp4' });
		expect(mergeBulk([a, b]).only).toBeNull();
		expect(mergeBulk([a, done({ changed: 2, only: null })]).only).toBeNull();
	});

	it('is a clean answer when every call was clean', () => {
		expect(mergeBulk([done({ changed: 1 }), done({ changed: 2 })])).toEqual(done({ changed: 3 }));
	});

	it('is a clean answer for no calls at all', () => {
		expect(mergeBulk([])).toEqual(done());
	});
});

describe('a write over more files than one request will take', () => {
	/* The whole reason this exists: "select all" means the whole query, and every write endpoint
	 * takes at most five hundred ids. */

	function ids(count: number): string[] {
		return Array.from({ length: count }, (_, at) => `a${at}`);
	}

	it('sends five hundred at a time and no more', async () => {
		const sent: number[] = [];
		const done = await overChunks(ids(1250), async (chunk) => {
			sent.push(chunk.length);
			return {
				changed: chunk.length,
				skipped: 0,
				reason: null,
				reason_many: null,
				vault_locked: false
			};
		});

		expect(sent).toEqual([500, 500, 250]);
		expect(done.changed).toBe(1250);
	});

	it('sends one request for a selection that fits, and none for an empty one', async () => {
		const sent: number[] = [];
		const send = async (chunk: string[]) => {
			sent.push(chunk.length);
			return {
				changed: chunk.length,
				skipped: 0,
				reason: null,
				reason_many: null,
				vault_locked: false
			};
		};

		await overChunks(ids(3), send);
		expect(sent).toEqual([3]);

		await overChunks([], send);
		expect(sent).toEqual([3]);
	});

	it('ADDS UP what was skipped, which merging answers deliberately does not', async () => {
		/* The distinction worth holding. `mergeBulk` covers several calls about the SAME files,
		 * so summing would report one hidden file as three. */
		const done = await overChunks(ids(1500), async (chunk) => ({
			changed: chunk.length - 2,
			skipped: 2,
			reason: "It's in Hidden.",
			reason_many: 'They are in Hidden.',
			vault_locked: true
		}));

		expect(done.skipped).toBe(6);
		expect(done.changed).toBe(1494);
		// One reason, not three copies of it: every chunk of one selection is refused for the same
		// cause, and a screen showing the sentence three times is a screen nobody reads.
		expect(done.reason).toBe("It's in Hidden.");
		expect(done.vault_locked).toBe(true);
	});

	it('reports what LANDED when a chunk fails, rather than throwing it all away', async () => {
		/* The chunks before a failure have already been written and nothing can put them back. */
		let calls = 0;
		const failure = new Error('the server went away');
		const done = await overChunks(ids(1500), async (chunk) => {
			calls += 1;
			if (calls === 3) throw failure;
			return {
				changed: chunk.length,
				skipped: 0,
				reason: null,
				reason_many: null,
				vault_locked: false
			};
		});

		expect(done.changed).toBe(1000);
		// Everything from the failed chunk onwards, because none of it was attempted.
		expect(done.skipped).toBe(500);
		expect(done.reason).toBeTruthy();
		expect(done.failure).toBe(failure);
		// And it stopped rather than carrying on into a server that is not answering.
		expect(calls).toBe(3);
	});

	it('says how many a fault in Sift left, and hands the fault on for its reference', async () => {
		const reference = '01MAVCFH6DKY83WD2J2A4WV2YS';
		const said = faultSaid(reference);
		const failure = new ApiError(500, said, said, undefined, false, false, undefined, reference);
		const left = await overChunks(ids(2), () => Promise.reject(failure));
		for (const one of [left, mergeBulk([done({ changed: 1 }), left])]) {
			announceSkipped(one);
			expect(lastToast()).toMatchObject({
				message: "2 files couldn't be included.",
				partFailure: failure
			});
		}
	});

	it('keeps the FIRST reason when later chunks give their own', async () => {
		const done = await overChunks(ids(1000), async (chunk) => ({
			changed: 0,
			skipped: chunk.length,
			reason: chunk[0] === 'a0' ? 'the first reason' : 'a later one',
			reason_many: chunk[0] === 'a0' ? 'the first reasons' : 'later ones',
			vault_locked: false
		}));

		expect(done.reason).toBe('the first reason');
		// Both halves come from the same chunk, or the toast is two different refusals in one line.
		expect(done.reason_many).toBe('the first reasons');
		expect(done.skipped).toBe(1000);
	});
});

/* THE COUNT AND THE SENTENCE ARE DECIDED IN TWO PLACES, and this is where they meet. */
describe('the reason agrees in number with the count beside it', () => {
	it('says it about ONE file when one was left out', () => {
		announceSkipped(
			done({
				changed: 2,
				skipped: 1,
				reason: 'This item is in Hidden. Unlock Hidden to include it.',
				reason_many: 'These items are in Hidden. Unlock Hidden to include them.',
				vault_locked: true
			})
		);

		expect(lastToast().message).toBe(
			"One file couldn't be included. This item is in Hidden. Unlock Hidden to include it."
		);
	});

	it('says it about SEVERAL when several were', () => {
		announceSkipped(
			done({
				changed: 2,
				skipped: 3,
				reason: 'This item is in Hidden. Unlock Hidden to include it.',
				reason_many: 'These items are in Hidden. Unlock Hidden to include them.',
				vault_locked: true
			})
		);

		expect(lastToast().message).toBe(
			"3 files couldn't be included. These items are in Hidden. Unlock Hidden to include them."
		);
	});

	it('falls back to the one wording it was given rather than explaining nothing', () => {
		// An older server, or a producer not yet taught the plural.
		announceSkipped(done({ changed: 0, skipped: 4, reason: 'That folder is read-only.' }));

		expect(lastToast().message).toBe("4 files couldn't be included. That folder is read-only.");
	});

	it('is picked by the number ASKED about, which is not always `skipped`', () => {
		// The stash-box scan pairs the same kind of sentence with a count of its own, and answers
		// in the same two fields without being a `BulkWriteDone` at all.
		const said = { reason: 'one', reason_many: 'many' };

		expect(reasonFor(said, 1)).toBe('one');
		expect(reasonFor(said, 2)).toBe('many');
		expect(reasonFor({ reason: null, reason_many: null }, 2)).toBeNull();
	});

	it('carries both wordings through a merge and through chunking', async () => {
		const merged = mergeBulk([
			done({ changed: 1 }),
			done({ changed: 1, skipped: 2, reason: 'one', reason_many: 'many' })
		]);
		expect([merged.reason, merged.reason_many]).toEqual(['one', 'many']);

		const chunked = await overChunks(['a'], async () =>
			done({ changed: 0, skipped: 1, reason: 'one', reason_many: 'many' })
		);
		expect([chunked.reason, chunked.reason_many]).toEqual(['one', 'many']);
	});
});
