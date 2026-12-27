// SPDX-License-Identifier: AGPL-3.0-or-later
/* Several folders kept from swaps, or let back into them, in one press. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ show: vi.fn(), keep: vi.fn() }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/components/swap/swap', () => ({ setKeptFromSwaps: mocks.keep }));

import { ApiError } from '$lib/api/client';
import { faultSaid } from '$lib/api/fault';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { keepFoldersFromSwaps, type PickedAt } from './folders-picked';

const PARENTS: Record<string, string | null> = { beach: null, dunes: 'beach' };
const at: PickedAt = {
	parentOf: (id) => PARENTS[id],
	nameOf: (id) => id,
	placeOf: () => undefined
};
const said = () => mocks.show.mock.calls.map(([words, how]) => [wordsOf(words), how.tone]);

beforeEach(() => {
	mocks.show.mockReset();
	mocks.keep.mockReset().mockResolvedValue({});
});

it('marks every picked folder, one inside another included, and says it once', async () => {
	await keepFoldersFromSwaps(['beach', 'dunes'], true, at);
	expect(mocks.keep.mock.calls).toEqual([
		['folder', 'beach', true],
		['folder', 'dunes', true]
	]);
	expect(said()).toEqual([
		["Sift won't offer beach and dunes in a swap, or any file inside", 'success']
	]);
});

it('keeps what stopped a folder beside the words, whether or not another went', async () => {
	const reference = '01MAVCFH6DKY83WD2J2A4WV2YS';
	const said = faultSaid(reference);
	const failure = new ApiError(500, said, said, undefined, false, false, undefined, reference);
	mocks.keep.mockImplementation(async (_kind: string, id: string) => {
		if (id === 'dunes') throw failure;
	});
	await keepFoldersFromSwaps(['beach', 'dunes'], false, at);
	await keepFoldersFromSwaps(['dunes'], false, at);
	expect(mocks.show.mock.calls.map(([words, how]) => [wordsOf(words), how])).toEqual([
		[
			"beach can be offered in a swap again. dunes couldn't be changed.",
			{ tone: 'info', partFailure: failure }
		],
		["dunes couldn't be changed", { tone: 'error', partFailure: failure }]
	]);
});

it('says which can be offered again, and which could not be changed', async () => {
	mocks.keep.mockImplementation(async (_kind: string, id: string) => {
		if (id === 'dunes') throw new Error('no');
	});
	await keepFoldersFromSwaps(['beach', 'dunes'], false, at);
	expect(said()).toEqual([
		["beach can be offered in a swap again. dunes couldn't be changed.", 'info']
	]);
});
