// SPDX-License-Identifier: AGPL-3.0-or-later
/* Share from a folder's menu: the panel opens on the folders handed to it, and on nothing else. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ fetchGrants: vi.fn(), put: vi.fn() }));
vi.mock('$lib/library/sharing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/sharing')>()),
	fetchUsers: async () => [{ id: 'u2', username: 'quillmoss', role: 'guest' }],
	fetchSources: async () => [],
	fetchVaultSources: async () => [],
	fetchGrants: mocks.fetchGrants,
	put: mocks.put
}));
vi.mock('$lib/library/guest-groups', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/guest-groups')>()),
	fetchGroups: async () => [],
	fetchGroupGrants: async () => []
}));

import { words } from '$lib/design/testing.svelte';
import FolderSheets from './FolderSheets.svelte';

const BEACH = { type: 'folder', id: 'f1', label: 'beach' };
const HARBOUR = { type: 'folder', id: 'f2', label: 'harbour' };
const onapplied = vi.fn();
let sheets: { share: (folders: { id: string; name: string }[]) => void };

const panel = () => document.querySelector<HTMLElement>('.share-sheet');

async function press(label: string): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		const found = [...(panel()?.querySelectorAll<HTMLButtonElement>('button') ?? [])].find((one) =>
			words(one).startsWith(label)
		);
		if (!found || found.disabled) throw new Error(`${label} can't be pressed`);
		found.click();
	});
	flushSync();
}

beforeEach(() => {
	vi.clearAllMocks();
	mocks.fetchGrants.mockResolvedValue([]);
	mocks.put.mockResolvedValue(undefined);
	sheets = mount(FolderSheets, { target: document.body, props: { onapplied } }) as typeof sheets;
	flushSync();
});

afterEach(() => {
	void unmount(sheets);
	document.body.innerHTML = '';
});

it('shares every folder handed to it with the guest pressed, and says when that is done', async () => {
	sheets.share([
		{ id: 'f1', name: 'beach' },
		{ id: 'f2', name: 'harbour' }
	]);
	await press('Share');
	await press('Apply');
	await vi.waitFor(() => expect(onapplied).toHaveBeenCalledTimes(1));
	expect(mocks.put.mock.calls.map(([target, guest, wanted]) => [target, guest, wanted])).toEqual([
		[BEACH, 'u2', 'shared'],
		[HARBOUR, 'u2', 'shared']
	]);
});

it('opens nothing for no folders', () => {
	sheets.share([]);
	flushSync();
	expect(panel()).toBeNull();
	expect(mocks.fetchGrants).not.toHaveBeenCalled();
});
