// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a folder menu's rows do when pressed: sharing, asking for a swap, and a refused mark. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	show: vi.fn(),
	things: vi.fn(),
	keptFromSwaps: vi.fn()
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/swap/ask.svelte', () => ({ swapAsk: { things: mocks.things } }));
vi.mock('$lib/entity/enrichment.svelte', () => ({ setKeptLocal: vi.fn() }));
vi.mock('$lib/components/swap/swap', () => ({ setKeptFromSwaps: mocks.keptFromSwaps }));

import { askForFolders, folderMarks, folderVerbs, pickedFolderVerbs } from './folder-verbs';

beforeEach(() => vi.clearAllMocks());

it('opens the sharing panel from Share', () => {
	const share = vi.fn();
	folderVerbs({ isAdmin: true, handlers: { share } })[0].run?.([]);
	expect(share).toHaveBeenCalledTimes(1);
});

it('shares every picked folder together, and keeps them all from swaps', () => {
	const share = vi.fn();
	const keepFromSwaps = vi.fn();
	const verbs = pickedFolderVerbs({
		isAdmin: true,
		ids: ['a', 'b'],
		hidden: false,
		keptLocal: false,
		keptFromSwaps: false,
		handlers: { share, keepFromSwaps }
	});
	verbs.find((verb) => verb.label === 'Share')?.run?.([]);
	verbs.find((verb) => verb.label === "Don't swap")?.run?.([]);
	expect(share).toHaveBeenCalledWith(['a', 'b']);
	expect(keepFromSwaps).toHaveBeenCalledWith(['a', 'b'], true);
});

it('asks for the folders themselves in a swap, by name', () => {
	const beach = { id: 'f1', name: 'beach', path: 'D:\\media\\beach' };
	askForFolders([beach, { id: 'f2', name: 'harbour' }]);
	expect(mocks.things).toHaveBeenCalledWith([
		{ kind: 'folder', id: 'f1', name: 'beach' },
		{ kind: 'folder', id: 'f2', name: 'harbour' }
	]);
});

it("says a folder's swap mark could not be changed, and reads nothing again", async () => {
	mocks.keptFromSwaps.mockRejectedValue(new Error('no'));
	const after = vi.fn();
	folderMarks({ id: 'f1' }, after).keepFromSwaps(true);
	await vi.waitFor(() => expect(mocks.show).toHaveBeenCalled());
	expect(mocks.show.mock.calls).toEqual([
		["Sift couldn't change whether this folder can be swapped", { tone: 'error' }]
	]);
	expect(after).not.toHaveBeenCalled();
});
