// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a press says on something that will not go in a swap, and the switch that lets it go. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { wordsOf, type ToastPiece, type ToastWords } from '$lib/components/common/toast-pieces';
import type { PickChoice } from '$lib/components/common/verbs';
import { toasts } from '$lib/shell/toasts.svelte';
import { refusedChoice, refusedMark, sayFileRefused, sayRefused } from '$lib/swap/refused';

interface Said {
	words: ToastWords;
	options: { action?: { label: string; run: () => void }; tone?: string };
}

let said: Said[];

beforeEach(() => {
	said = [];
	vi.spyOn(toasts, 'show').mockImplementation(((words: ToastWords, options: Said['options']) =>
		said.push({ words, options })) as never);
	vi.spyOn(api, 'get');
	vi.spyOn(api, 'put').mockResolvedValue({} as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

const standing = (over: object) =>
	vi.mocked(api.get).mockResolvedValue({
		by: [],
		kept_local_here: false,
		kept_out_here: false,
		...over
	} as never);

describe('the mark on a row', () => {
	it('is Kept local before kept out of Swaps, and nothing for neither', () => {
		expect(refusedMark({ keep_local: true, keep_from_swaps: true })).toBe('local');
		expect(refusedMark({ keep_from_swaps: true })).toBe('swap');
		expect(refusedMark({ keep_local: null })).toBeNull();
	});

	it("refuses a chooser's row in words, and leaves an open one as it was", () => {
		const choice = { id: 'p1', label: 'Ada Byron' } as unknown as PickChoice;
		expect(refusedChoice(choice, {})).toBe(choice);
		expect(refusedChoice(choice, { keep_local: true }).refused).toBe(
			'Not included because lookups are off'
		);
		expect(refusedChoice(choice, { keep_from_swaps: true }).refused).toBe(
			"You can't add this to a Swap"
		);
	});
});

describe('a press on a refused person', () => {
	it('says why with a way to them, and lets them back into Swaps', async () => {
		sayRefused('person', 'p1', 'Ada Byron', 'swap');

		expect(wordsOf(said[0].words)).toBe(
			"Ada Byron can't be included because swapping is turned off"
		);
		expect(said[0].words[0]).toMatchObject({ kind: 'person', id: 'p1' });
		expect(said[0].options.action?.label).toBe('Allow swapping');

		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(api.put).toHaveBeenCalledWith('/swap/keep-out/person/p1', { body: { kept_out: false } });
		expect(wordsOf(said[1].words)).toBe('You can add Ada Byron to a Swap again');
		expect(said[1].words[1]).toMatchObject({ kind: 'person', id: 'p1' });
	});

	it('says so when the switch could not be changed', async () => {
		vi.mocked(api.put).mockRejectedValue(new Error('no'));
		sayRefused('person', 'p1', 'Ada Byron', 'swap');
		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(said[1]).toMatchObject({
			words: "Sift couldn't change the Swap setting",
			options: { tone: 'error' }
		});
	});

	it('takes Kept local off through its own switch', async () => {
		sayRefused('tag', 't1', 'beach', 'local');
		expect(said[0].options.action?.label).toBe('Allow enrichment');
		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(api.put).toHaveBeenCalledWith('/stash-boxes/enrichment/tag/t1/keep-local', {
			body: { kept_local: false }
		});
	});
});

describe('a press on a refused file', () => {
	it("offers the file's own switch where the mark is its own", async () => {
		standing({ kept_out_here: true });
		await sayFileRefused('f1', 'harbor-walk.mp4');
		expect(wordsOf(said[0].words)).toBe(
			"harbor-walk.mp4 isn't offered, because the file is kept out of Swaps"
		);
		expect(said[0].words[0]).toMatchObject({ kind: 'asset', id: 'f1' });
		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(api.put).toHaveBeenCalledWith('/swap/keep-out/asset/f1', { body: { kept_out: false } });
		expect(wordsOf(said[1].words)).toBe('You can add harbor-walk.mp4 to a Swap again');
	});

	it.each([
		['local', 'kept local'],
		['swap', 'kept out of Swaps']
	])('leads to what keeps it back when that is a %s mark above it', async (mark, words) => {
		standing({ by: [{ mark, kind: 'person', id: 'p1', name: 'Ada Byron' }] });
		await sayFileRefused('f1', 'harbor-walk.mp4');
		expect(wordsOf(said[0].words)).toBe(
			`harbor-walk.mp4 isn't offered, because the file is filed under Ada Byron, who is ${words}`
		);
		expect((said[0].words as ToastPiece[]).find((run) => run.id === 'p1')).toMatchObject({
			kind: 'person',
			id: 'p1'
		});
		expect(said[0].options.action).toBeUndefined();
	});

	it('says the kind of what keeps it back where that has no name here, and a locked tile', async () => {
		standing({ by: [{ mark: 'swap', kind: 'folder', id: null, name: null }] });
		await sayFileRefused('f1', null);
		expect(wordsOf(said[0].words)).toBe(
			"This file isn't offered, because the file is in a folder, which is kept out of Swaps"
		);
	});

	it('says only that it is not offered when it could not be asked', async () => {
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await sayFileRefused('f1', 'harbor-walk.mp4');
		expect(wordsOf(said[0].words)).toBe("harbor-walk.mp4 isn't offered in a Swap");
	});
});
