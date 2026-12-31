// SPDX-License-Identifier: AGPL-3.0-or-later
/* Add to on a folder whose files cannot be read. */
import { beforeEach, expect, it, vi } from 'vitest';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get: vi.fn() } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));
vi.mock('$lib/search/suggestions.svelte', () => ({ sayWhoAFolderIs: vi.fn() }));

import { wordsOf } from '$lib/components/common/toast-pieces';
import type { Verb, VerbPick } from '$lib/components/common/verbs';
import { overFolder } from './folder-add-to';

const CHOICE = { id: 'c1', name: 'evening walks' };
const FOLDER = { id: 'f1', name: 'beach' };

const pick = {
	kind: 'collection',
	plural: 'Collections',
	ask: vi.fn(),
	pick: vi.fn(async () => 'landed' as const),
	already: vi.fn(async () => ({ c1: 'all' as const }))
} satisfies VerbPick;
const favorite = vi.fn();
const more: Verb = { id: 'more', label: 'More', icon: 'add', children: [] };
const door: Verb = {
	id: 'add-to',
	label: 'Add to',
	icon: 'add',
	children: [
		{ id: 'collect', label: 'Collection', icon: 'add', pick },
		{ id: 'favorite', label: 'Favorite', icon: 'add', run: favorite },
		more
	]
};

beforeEach(() => vi.clearAllMocks());

const said = () => show.mock.calls.map(([words, how]) => [wordsOf(words), how]);
const COULD_NOT = [
	"Sift couldn't load the files in beach",
	{ tone: 'error', failure: expect.anything() }
];

it('says so and adds nothing, then reads again at the next press', async () => {
	const files = vi.fn().mockRejectedValueOnce(new Error('no')).mockResolvedValue(['a']);
	const row = overFolder(door, FOLDER, files).children![0];
	expect(await row.pick!.pick([], CHOICE)).toBe('refused');
	expect(said()).toEqual([COULD_NOT]);
	expect(pick.pick).not.toHaveBeenCalled();

	expect(await row.pick!.pick([], CHOICE)).toBe('landed');
	expect(pick.pick).toHaveBeenCalledWith(['a'], CHOICE);
});

it('draws the list with no marks, and says nothing until something is picked', async () => {
	const files = vi.fn().mockRejectedValue(new Error('no'));
	const row = overFolder(door, FOLDER, files).children![0];
	expect(await row.pick!.already!([])).toEqual({});
	expect(show).not.toHaveBeenCalled();
});

it('says so for a row that acts at the press, which does nothing', async () => {
	const files = vi.fn().mockRejectedValue(new Error('no'));
	overFolder(door, FOLDER, files).children![1].run!([]);
	await vi.waitFor(() => expect(show).toHaveBeenCalled());
	expect(said()).toEqual([COULD_NOT]);
	expect(favorite).not.toHaveBeenCalled();
});

it('leaves a row that only opens another list as it was', () => {
	expect(overFolder(door, FOLDER, vi.fn()).children![2]).toBe(more);
});
