/* The verbs a menu calls by name, and what a delete says for each kind of wall. */

import { afterEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, put: mocks.put, post: vi.fn(), del: vi.fn() }
}));

import type { EntityKind } from '$lib/entity/related.svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import { WallVerbs, type WallRow } from './wall-verbs.svelte';

function wall(kind: EntityKind, rows: WallRow[]) {
	const changed = vi.fn();
	const clear = vi.fn();
	return {
		verbs: new WallVerbs({ kind: () => kind, rows: () => rows, changed, clear }),
		changed,
		clear
	};
}

const row = (id: string, name: string, count?: number): WallRow => ({ id, name, count });

afterEach(() => {
	swapAsk.open = false;
	vi.resetAllMocks();
});

function said(kind: EntityKind, ...rows: WallRow[]): string {
	const { verbs } = wall(kind, rows);
	verbs.handlers.remove?.(rows.map((one) => one.id));
	expect(verbs.confirmOpen).toBe(true);
	return verbs.deleteConsequence;
}

it('says a deleted Site leaves its people and files, one or several', () => {
	expect(said('site', row('s1', 'Quillhouse', 1))).toBe(
		'Sift no longer knows where 1 file came from, and deletes any sharing set on the Site. The people and the files stay.'
	);
	expect(said('site', row('s1', 'Quillhouse', 1), row('s2', 'marram'))).toBe(
		'Sift removes these Sites from the files filed under them. Any sharing set on these Sites is deleted too, and the people and the files stay.'
	);
});

it('says a deleted Collection is only a list, one or several', () => {
	expect(said('collection', row('c1', 'marram', 3))).toBe(
		"Sift deletes the list of 3 files, and any sharing set on it. The files themselves aren't touched and stay exactly where they are."
	);
	expect(said('collection', row('c1', 'marram', 3), row('c2', 'dunes', 4))).toBe(
		'Sift deletes "marram" (3 files) and "dunes" (4 files), and any sharing set on these Collections. The files themselves aren\'t touched and stay exactly where they are.'
	);
});

it.each([
	['one picture', [row('x1', 'marram', 1)], 'The 1 picture stays exactly where it is on disk.'],
	[
		'several pictures',
		[row('x1', 'marram', 1200), row('x2', 'dunes', 34)],
		'The pictures in "marram" (1,200 pictures) and "dunes" (34 pictures) stay exactly where they are on disk.'
	],
	[
		'a count nobody has',
		[row('x1', 'marram', 5), row('x2', 'dunes')],
		'The pictures in these Photo Sets stay exactly where they are on disk.'
	]
])('says a deleted Photo Set of %s keeps them on disk', (_what, rows, words) => {
	expect(said('photo_set', ...rows)).toBe(
		`${words} Only the grouping is deleted, and you can't undo the deletion.`
	);
});

it('opens the rename on the row pressed, with its name to type over', () => {
	const { verbs, changed } = wall('person', [row('p1', 'Bryn Calloway'), row('p2', 'Nadia Vance')]);
	verbs.handlers.rename?.(['p2']);
	expect(verbs.renameOpen).toBe(true);
	expect(verbs.renaming?.id).toBe('p2');
	expect(verbs.renameTo).toBe('Nadia Vance');

	verbs.changed();
	expect(changed).toHaveBeenCalledOnce();
});

it('asks for a swap of the rows picked, by name, and lets them go once it is sent', () => {
	const { verbs, clear } = wall('tag', [row('t1', 'marram'), row('t2', 'dunes'), row('t3', 'sea')]);
	verbs.handlers.ask?.(['t1', 't3']);

	expect(swapAsk.open).toBe(true);
	expect(swapAsk.asking.things).toEqual([
		{ kind: 'tag', id: 't1', name: 'marram' },
		{ kind: 'tag', id: 't3', name: 'sea' }
	]);
	expect(clear).not.toHaveBeenCalled();
	swapAsk.asking.done?.();
	expect(clear).toHaveBeenCalledOnce();
});

it("keeps the pick when keeping one of them out of swaps is refused, marking only the other's row", async () => {
	mocks.get.mockImplementation(async (path: string) => ({
		id: path.split('/').at(-1),
		subject: 'tag',
		kept_out: false,
		kept_out_here: false
	}));
	mocks.put.mockImplementation(async (path: string) => {
		if (path.endsWith('/t2')) throw new Error('offline');
		return { id: 't1', subject: 'tag', kept_out: true, kept_out_here: true };
	});
	const { verbs, clear } = wall('tag', [row('t1', 'marram'), row('t2', 'dunes')]);
	// The menu has read where each stands before anybody can press the row.
	expect(verbs.keptFromSwaps(['t1'])).toBe(false);
	expect(verbs.keptFromSwaps(['t2'])).toBe(false);
	await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
	await Promise.all(mocks.get.mock.results.map((one) => one.value));

	verbs.handlers.keepFromSwaps?.(['t1', 't2'], true);
	await vi.waitFor(() => expect(verbs.keptFromSwaps(['t1'])).toBe(true));
	expect(mocks.put).toHaveBeenCalledTimes(2);
	expect(verbs.keptFromSwaps(['t2'])).toBe(false);
	expect(clear).not.toHaveBeenCalled();
});
