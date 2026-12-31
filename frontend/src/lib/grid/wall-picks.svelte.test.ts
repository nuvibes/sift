/*
 * A selection of everything a wall matches, without the wall: what is in it, what is unticked, and
 * what is asked of the server.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { contentsSource } from '$lib/library/collections.svelte';
import { MOST_UNTICKED } from '$lib/library/kept-selection.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { Grid, LOOP_SOURCE, type GridItem, type RowSource, type WallQuery } from './grid.svelte';
import { filesAskedFor, WallPicks } from './wall-picks.svelte';

const server = vi.hoisted(() => ({ files: 5000, rows: 5000, failing: false, lost: false }));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	return {
		...real,
		api: {
			get: vi.fn(async (path: string, options?: { query?: Record<string, number> }) => {
				if (server.failing) throw new real.ApiError(500, 'no');
				if (path.startsWith('/selections/')) {
					if (server.lost) throw new real.ApiError(404, 'gone');
					return { id: 'sel', files: server.files, state: 'ready', task: null };
				}
				const { offset = 0, limit = 50 } = options?.query ?? {};
				const many = Math.max(0, Math.min(limit, server.rows - offset));
				return {
					items: Array.from({ length: many }, (_, each) => ({ id: `a${offset + each}` })),
					total: server.rows,
					limit,
					offset
				};
			}),
			post: vi.fn(async () => {
				if (server.failing) throw new real.ApiError(500, 'no');
				return { id: 'sel', files: server.files, state: 'ready', task: null };
			}),
			del: vi.fn(async () => undefined)
		}
	};
});

const { api } = await import('$lib/api/client');
let query: WallQuery = {};
let made: WallPicks;

function picks(source?: RowSource): WallPicks {
	made = new WallPicks({
		grid: new Grid(source),
		query: () => query,
		fileOf: (row: GridItem) => row.asset_id ?? row.id,
		wall: '/browse'
	});
	return made;
}

it('selects a Collection\u2019s own files by its id, with the wall\u2019s filters still holding', async () => {
	query = { q: 'low', collections: ['reeds'] };
	const all = picks(contentsSource('c1'));
	expect(all.bar.onselecteverything).toBeDefined();
	await all.pickEverything();
	expect(vi.mocked(api.post).mock.calls.at(-1)).toEqual([
		'/selections',
		{
			query: {
				q: 'low',
				collections: ['reeds', 'c1'],
				// The tab's own mark first, so two tabs on one wall keep a selection each.
				wall: expect.stringMatching(/^[0-9a-f]{12} \/browse$/)
			}
		}
	]);
	expect(all.count).toBe(server.files);
});

async function everything(): Promise<WallPicks> {
	const all = picks();
	await all.pickEverything();
	return all;
}

beforeEach(() => {
	Object.assign(server, { files: 5000, rows: 5000, failing: false, lost: false });
	query = {};
	toasts.clear();
	vi.clearAllMocks();
});
afterEach(() => made?.leave());

const said = () => toasts.items.at(-1)?.message;
const page = Array.from({ length: 10 }, (_, each) => `a${each}`);

describe('which files a question matches', () => {
	it('is not changed by the order, the shuffle or the pins', () => {
		expect(filesAskedFor({ q: 'fen', sort: 'random', seed: '4', pinned_first: '1' })).toBe(
			filesAskedFor({ meaning: '0', q: 'fen' })
		);
	});

	it('is changed by the words, a filter and how it is searched', () => {
		const asked = filesAskedFor({ q: 'fen' });
		const others: WallQuery[] = [
			{ q: 'reeds' },
			{ q: 'fen', fav: 'yes' },
			{ q: 'fen', meaning: '1' }
		];
		for (const other of others) expect(filesAskedFor(other)).not.toBe(asked);
	});
});

describe('everything, less what is unticked', () => {
	it('holds a file on no page yet, and names none of them by id', async () => {
		const all = await everything();
		expect(all.count).toBe(5000);
		expect(all.has('a4321')).toBe(true);
		expect(all.ordered(page)).toEqual([]);
	});

	it('takes a run off and puts part of it back in one sweep', async () => {
		const all = await everything();
		all.beginRun('a2');
		all.extendTo('a6', page);
		expect(all.count).toBe(4995);
		all.extendTo('a4', page);
		all.endRun();
		expect(all.everything?.asked.except_ids).toEqual(['a2', 'a3', 'a4']);
	});

	it('carries a shift-click on as the tile it runs from stands', async () => {
		const all = await everything();
		all.toggle('a1');
		all.pick('a3', { shiftKey: true }, page);
		expect(all.everything?.asked.except_ids).toEqual(['a1', 'a2', 'a3']);
		all.toggle('a1');
		all.pick('a2', { shiftKey: true }, page);
		expect(all.everything?.asked.except_ids).toEqual(['a3']);
	});

	it('takes an untick back and puts it back again', async () => {
		const all = await everything();
		all.toggle('a1');
		expect(all.undo()).toBe(true);
		expect(all.has('a1')).toBe(true);
		expect(all.redo()).toBe(true);
		expect(all.has('a1')).toBe(false);
		expect(all.redo()).toBe(false);
	});

	it('ticks the page again on select all, then lets go', async () => {
		const all = await everything();
		all.toggle('a1');
		all.toggleAll(page);
		expect(all.count).toBe(5000);
		all.toggleAll(page);
		expect(all.everything).toBeNull();
		expect(api.del).toHaveBeenCalledWith('/selections/sel');
	});

	it('is let go with its last file unticked', async () => {
		server.files = 2;
		const all = await everything();
		all.toggle('a0');
		all.toggle('a1');
		expect(all.everything).toBeNull();
		expect(all.count).toBe(0);
	});

	it('leaves out a file imported since, which the server never listed', async () => {
		vi.mocked(api.post).mockResolvedValueOnce({
			id: '01KDQ00000000000000000000M',
			files: 5000,
			state: 'ready',
			task: null
		});
		const all = await everything();
		expect(all.has('01KDPZZZZZ0000000000000000')).toBe(true);
		expect(all.has('01KDQ00001000000000000000A')).toBe(false);
		all.toggle('01KDQ00001000000000000000A');
		expect(all.count).toBe(5000);
		expect(said()).toContain(
			"You imported this file after you selected everything, so it isn't selected"
		);
	});
});

describe('the most that can be unticked', () => {
	const many = Array.from({ length: MOST_UNTICKED + 1 }, (_, each) => `a${each}`);

	it('is taken, and one more is not: the bar is told, and offers to start again', async () => {
		server.files = 50_000;
		const all = await everything();
		all.beginRun('a0');
		all.extendTo(many.at(-1)!, many);
		expect(all.count).toBe(50_000);
		expect(all.bar.onstartagain).toBeDefined();
		all.extendTo(many.at(-2)!, many);
		expect(all.count).toBe(50_000 - MOST_UNTICKED);
		all.toggle('a20000');
		expect(all.has('a20000')).toBe(true);

		await all.bar.onstartagain?.();
		expect(all.count).toBe(50_000);
		expect(all.bar.onstartagain).toBeUndefined();
		expect(api.del).toHaveBeenCalledTimes(1);
	});
});

describe('what the bar is told', () => {
	it('offers everything on a wall of files alone', () => {
		expect(picks().bar.onselecteverything).toBeDefined();
		expect(picks(LOOP_SOURCE).bar.onselecteverything).toBeUndefined();
	});
});

describe('the server saying no', () => {
	it('picks nothing where the selection could not be made', async () => {
		server.failing = true;
		const all = await everything();
		expect(all.everything).toBeNull();
		expect(said()).toBeDefined();
	});

	it('lets go of one a newer selection has replaced, and of no other', async () => {
		const all = await everything();
		await all.refused();
		expect(all.everything).not.toBeNull();
		server.lost = true;
		await all.refused();
		expect(all.everything).toBeNull();
	});

	it('does not take a selection of a question the wall has moved on from', async () => {
		const all = picks();
		const making = all.pickEverything();
		query = { q: 'reeds' };
		await making;
		expect(all.everything).toBeNull();
		expect(api.del).toHaveBeenCalledWith('/selections/sel');
	});
});

describe('by id, for an action that takes no more than a thousand', () => {
	it('reads the files that are left, on every page, and holds them by id', async () => {
		Object.assign(server, { files: 1002, rows: 1002 });
		const all = await everything();
		for (const id of ['a0', 'a500', 'a1001']) all.toggle(id);
		const ids = await all.byId();
		expect(ids).toHaveLength(999);
		expect(ids).not.toContain('a500');
		expect(all.everything).toBeNull();
		expect(all.count).toBe(999);
	});

	it('hands over none where the wall shows other files by now', async () => {
		Object.assign(server, { files: 900, rows: 901 });
		const all = await everything();
		expect(await all.byId()).toBeNull();
		expect(all.count).toBe(0);
		expect(said()).toContain('changed after you selected them');
	});

	it('hands over none, and keeps the selection, where they could not be read', async () => {
		const all = await everything();
		server.failing = true;
		expect(await all.byId()).toBeNull();
		expect(all.count).toBe(5000);
	});

	it('is refused to a swap past what one offers', async () => {
		const all = await everything();
		await all.forASwap();
		expect(all.count).toBe(0);
		expect(said()).toBe('Select up to 1,000 files to add them to a Swap');
	});
});
