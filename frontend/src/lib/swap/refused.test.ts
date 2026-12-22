// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a press says on something that will not go in a swap, and the switch that lets it go. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { wordsOf, type ToastWords } from '$lib/components/common/toast-pieces';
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
	it('is Kept local before kept out of swaps, and nothing for neither', () => {
		expect(refusedMark({ keep_local: true, keep_from_swaps: true })).toBe('local');
		expect(refusedMark({ keep_from_swaps: true })).toBe('swap');
		expect(refusedMark({ keep_local: null })).toBeNull();
	});

	it("refuses a chooser's row in words, and leaves an open one as it was", () => {
		const choice = { id: 'p1', label: 'Ada Byron' } as unknown as PickChoice;
		expect(refusedChoice(choice, {})).toBe(choice);
		expect(refusedChoice(choice, { keep_local: true }).refused).toBe('Kept local, so not offered');
		expect(refusedChoice(choice, { keep_from_swaps: true }).refused).toBe(
			'Kept out of swaps, so not offered'
		);
	});
});

describe('a press on a refused person', () => {
	it('says why with a way to them, and lets them back into swaps', async () => {
		sayRefused('person', 'p1', 'Ada Byron', 'swap');

		expect(wordsOf(said[0].words)).toBe("Ada Byron is kept out of swaps, so it isn't offered");
		expect(said[0].words[0]).toMatchObject({ kind: 'person', id: 'p1' });
		expect(said[0].options.action?.label).toBe('Allow swapping');

		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(api.put).toHaveBeenCalledWith('/swap/keep-out/person/p1', { body: { kept_out: false } });
		expect(wordsOf(said[1].words)).toBe('Ada Byron can be offered in swaps again');
		expect(said[1].words[0]).toMatchObject({ kind: 'person', id: 'p1' });
	});

	it('says so when the switch could not be changed', async () => {
		vi.mocked(api.put).mockRejectedValue(new Error('no'));
		sayRefused('person', 'p1', 'Ada Byron', 'swap');
		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(said[1]).toMatchObject({
			words: "The swap setting couldn't be changed",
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
		await sayFileRefused('f1');
		expect(wordsOf(said[0].words)).toBe("This file is kept out of swaps, so it isn't offered");
		said[0].options.action?.run();
		await vi.waitFor(() => expect(said).toHaveLength(2));
		expect(api.put).toHaveBeenCalledWith('/swap/keep-out/asset/f1', { body: { kept_out: false } });
	});

	it.each([
		['local', "This file is kept local because it's filed under Ada Byron"],
		['swap', "This file is kept out of swaps because it's filed under Ada Byron"]
	])('leads to what keeps it back when that is a %s mark above it', async (mark, words) => {
		standing({ by: [{ mark, kind: 'person', id: 'p1', name: 'Ada Byron' }] });
		await sayFileRefused('f1');
		expect(wordsOf(said[0].words)).toBe(words);
		expect(said[0].words[1]).toMatchObject({ kind: 'person', id: 'p1' });
		expect(said[0].options.action).toBeUndefined();
	});

	it('says as much as it knows when what keeps it back has no name here', async () => {
		standing({});
		await sayFileRefused('f1');
		expect(said[0].words).toBe(
			"This file isn't offered, because something it's filed under is kept out of swaps"
		);
	});

	it('says only that it is not offered when it could not be asked', async () => {
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await sayFileRefused('f1');
		expect(said[0].words).toBe("This file isn't offered in a swap");
	});
});
