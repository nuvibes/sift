/* Each act over everything a wall matches: what it sends in place of ids, and what its task's end
 * says. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { VerbPick } from '$lib/components/common/verbs';
import { FOLLOWED_EVERY_MS } from '$lib/library/kept-selection.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import { EverythingActions } from './everything-actions.svelte';
import { Grid } from './grid.svelte';
import { WallPicks } from './wall-picks.svelte';

const server = vi.hoisted(() => ({
	task: null as Record<string, unknown> | null,
	refused: null as string | null,
	lost: false,
	hidden: null as number | null,
	on: { tags: { all: ['one'], some: [] }, collections: { all: [], some: [] } }
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	return {
		...real,
		api: {
			get: vi.fn(async (path: string) => {
				if (!path.startsWith('/selections/')) return { items: [], total: 0 };
				if (server.lost) throw new real.ApiError(404, 'gone');
				return { id: 'sel', files: 5000, state: 'ready', task: server.task };
			}),
			post: vi.fn(async (path: string) => {
				if (path === '/assets/memberships') return server.on;
				if (path === '/selections')
					return { id: 'sel', files: 5000, hidden: server.hidden, state: 'ready', task: null };
				if (server.refused) {
					const words = server.refused;
					throw new real.ApiError(409, words, words, undefined, false, true);
				}
				return { changed: 0, skipped: 0, job_id: 'job' };
			}),
			del: vi.fn(async () => undefined)
		}
	};
});

const { api, ApiError } = await import('$lib/api/client');
const LIST: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'refused',
	unpick: async () => 'landed',
	already: async () => ({})
};
const lists = { tag: LIST, collect: LIST, photoSet: LIST, song: LIST };
const selection = { id: 'sel', except_ids: ['a7'] };

let picks: WallPicks;
let acts: EverythingActions;

beforeEach(async () => {
	vi.useFakeTimers();
	Object.assign(server, { task: null, refused: null, lost: false, hidden: null });
	session.viewer = { role: 'admin' } as Viewer;
	toasts.clear();
	picks = new WallPicks({
		grid: new Grid(),
		query: () => ({}),
		fileOf: (row) => row.id,
		wall: '/browse'
	});
	acts = new EverythingActions(picks);
	await picks.pickEverything();
	picks.toggle('a7');
	vi.clearAllMocks();
});

afterEach(() => {
	session.viewer = undefined;
	toasts.clear();
	vi.useRealTimers();
});

const all = () => picks.everything!;
const said = () => toasts.items.at(-1);
const passes = () => vi.advanceTimersByTimeAsync(FOLLOWED_EVERY_MS);

describe('what each act sends', () => {
	it.each([
		['a heart', () => acts.favorite(all(), true), '/assets/favorite', { favorite: true }],
		['stars', () => acts.rate(all(), 4), '/assets/rating', { rating: 4 }],
		['a pin', () => acts.pin(all(), true), '/assets/pin', { pinned: true }],
		['a move', () => acts.move(all(), 'd-reeds'), '/assets/move', { folder_id: 'd-reeds' }],
		['a delete', () => acts.remove(all(), 'disk'), '/assets/delete', { mode: 'disk' }]
	])(
		'%s is one request for all of them, and the last of the selection',
		async (_, act, to, body) => {
			await act();
			expect(vi.mocked(api.post).mock.calls).toEqual([[to, { body: { selection, ...body } }]]);
			expect(picks.count).toBe(0);
		}
	);

	it.each([
		['tag', '/assets/tags', { tag_ids: ['one'], add: true }],
		['collect', '/collections/one/items', { action: 'add' }],
		['photoSet', '/photo-sets/one/items', {}],
		['song', '/songs/one/files', {}]
	] as const)(
		'a pick from the %s list keeps the selection for the next',
		async (list, to, body) => {
			const { pick } = acts.handlers(all(), lists, true)[list];
			expect(await pick([], { id: 'one', name: 'dunes' })).toBe('landed');
			expect(api.post).toHaveBeenCalledWith(to, { body: { selection, ...body } });
			expect(picks.count).toBe(4999);
		}
	);

	it('ticks what every file is on, and a press takes it off all of them', async () => {
		const { tag, collect, photoSet, song } = acts.handlers(all(), lists, true);
		expect(await tag.already!([])).toEqual({ one: 'all' });
		expect(await collect.already!([])).toEqual({});
		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/assets/memberships', { body: { selection } }]
		]);

		const one = { id: 'one', name: 'dunes' };
		for (const list of [tag, collect, photoSet, song])
			expect(await list.unpick!([], one)).toBe('landed');
		expect(vi.mocked(api.post).mock.calls.slice(1)).toEqual([
			['/assets/tags', { body: { selection, tag_ids: ['one'], add: false } }],
			['/collections/one/items', { body: { selection, action: 'remove' } }],
			['/photo-sets/one/items', { query: { remove: true }, body: { selection } }],
			['/songs/one/files', { query: { remove: true }, body: { selection } }]
		]);
		expect(picks.count).toBe(4999);
		// Written to since, so asked again; and after an answer that never came.
		vi.mocked(api.post).mockRejectedValueOnce(new Error('down'));
		await expect(tag.already!([])).rejects.toThrow('down');
		expect(await tag.already!([])).toEqual({ one: 'all' });
		expect(api.post).toHaveBeenLastCalledWith('/assets/memberships', { body: { selection } });
	});

	it('is said in the server\u2019s words where it is refused, and unticks the row', async () => {
		server.refused = 'Sift is still working on that selection.';
		const { tag } = acts.handlers(all(), lists, true);
		expect(await tag.pick([], { id: 'one', name: 'dunes' })).toBe('refused');
		expect(said()?.message).toBe('Sift is still working on that selection');
		expect(picks.count).toBe(4999);
	});
});

it('says a task a pause holds is paused, with how far it got', async () => {
	await acts.remove(all(), 'disk');
	const task = { job_id: 'job', title: 'Delete 4,999 files from disk', progress: 0.02 };
	server.task = { ...task, state: 'paused', note: 'Deleted 96 files from disk.' };
	await passes();
	expect(said()?.message).toBe(
		'Delete 4,999 files from disk \u2014 Paused. Deleted 96 files from disk.'
	);
	server.task = { ...task, state: 'paused', note: null };
	await passes();
	expect(said()?.message).toBe('Delete 4,999 files from disk \u2014 Paused');
});

describe('hiding everything', () => {
	const done = (note: string | null) => ({
		job_id: 'job',
		title: 'Working on selected files',
		state: 'done',
		progress: 1,
		note
	});
	afterEach(() => {
		vault.unlocked = false;
		vi.restoreAllMocks();
	});

	it('says so once the task has done it, and Undo asks for the PIN and brings them back', async () => {
		await acts.hide(all(), true);
		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/assets/vault', { body: { selection, vault: true } }]
		]);
		expect(picks.count).toBe(0);
		expect(said()?.message).toBe('Working on the files you selected');
		// With Hidden locked, the note leaves the files out of its count.
		server.task = done(null);
		await passes();
		expect(said()?.message).toBe('Hid the files you selected. Unlock Hidden to see what you hid.');
		expect(api.del).not.toHaveBeenCalled();

		const asks = vi.spyOn(vaultPrompt, 'opened').mockResolvedValueOnce(false);
		const undo = said()!.action!;
		undo.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(said()?.message).toBe('The files stayed hidden, because Hidden is still locked');
		expect(api.post).toHaveBeenCalledTimes(1);

		asks.mockImplementationOnce(async () => (vault.unlocked = true));
		undo.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(api.post).toHaveBeenLastCalledWith('/assets/vault', {
			body: { selection, vault: false }
		});
		server.task = done('Updated Hidden for 4,999 files.');
		await passes();
		expect(said()?.message).toBe('Unhid 4,999 files');
		expect(said()?.action).toBeUndefined();
		expect(api.del).toHaveBeenCalled();
	});

	it.each([
		[true, 0, true],
		[true, 12, false],
		[false, 12, false],
		[false, 5000, true]
	])(
		'with Hidden open, hiding (%s) with %i hidden before offers an Undo: %s',
		async (hide, hidden, offered) => {
			vault.unlocked = true;
			server.hidden = hidden;
			await picks.pickEverything();
			await acts.hide(all(), hide);
			server.task = done('Updated Hidden for 4,999 files.');
			await passes();
			expect(said()?.action?.label).toBe(offered ? 'Undo' : undefined);
		}
	);

	it('offers no Undo with Hidden open, when nobody knows what was hidden before', async () => {
		vault.unlocked = true;
		await acts.hide(all(), true);
		server.task = done('Updated Hidden for 4,999 files.');
		await passes();
		expect(said()).toMatchObject({
			message: 'Hid 4,999 files. Still shown here because Hidden is unlocked.',
			action: undefined
		});
		expect(api.del).toHaveBeenCalledTimes(1);
	});

	it('says where a PIN is made when there is none, and keeps the selection', async () => {
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(409, 'Create a PIN'));
		await acts.hide(all(), true);
		expect(said()?.message).toContain('Create a PIN in ');
		expect(picks.count).toBe(4999);
	});
});

it('is not let go while a press is on its way', async () => {
	let answer = (_: unknown) => {};
	vi.mocked(api.post).mockImplementationOnce(() => new Promise((done) => (answer = done)));
	const pressed = acts.handlers(all(), lists, true).tag.pick([], { id: 'one', name: 'dunes' });
	picks.clear();
	expect(api.del).not.toHaveBeenCalled();
	server.task = { job_id: 'job', title: 'Tag', state: 'done', progress: 1, note: 'Done.' };
	answer({ job_id: 'job' });
	await pressed;
	expect(api.del).not.toHaveBeenCalled();
	await vi.advanceTimersByTimeAsync(FOLLOWED_EVERY_MS);
	expect(api.del).toHaveBeenCalledTimes(1);
});

it('is asked after by its own task, whichever has the selection now', async () => {
	await acts.rate(all(), 4);
	await passes();
	expect(api.get).toHaveBeenCalledWith('/selections/sel', { query: { task: 'job' } });
});

describe('its task', () => {
	const task = (more: object) => ({
		job_id: 'job',
		title: 'Save the ratings of 4,999 files',
		state: 'running',
		progress: 0,
		note: null,
		...more
	});

	it('counts through the files and can be canceled by an admin alone', async () => {
		await acts.rate(all(), 4);
		server.task = task({ progress: 0.5 });
		await passes();
		expect(said()?.progress).toEqual({ value: 2500, max: 4999 });
		said()!.close!.run();
		expect(api.post).toHaveBeenLastCalledWith('/jobs/job/cancel');

		toasts.clear();
		session.viewer = { role: 'guest' } as Viewer;
		await picks.pickEverything();
		await acts.rate(all(), 4);
		expect(said()?.close).toBeUndefined();
	});

	it.each([
		['done', 'Saved the ratings of 4,999 files.', 'success', 'Gave 2 stars to 4,999 files'],
		['done', null, 'success', 'Save the ratings of 4,999 files'],
		['failed', null, 'error', "The task didn't finish. Open Activity to see why."],
		['canceled', null, 'info', 'Canceled']
	])('that ends %s with the note %j says so once', async (state, note, tone, words) => {
		await acts.rate(all(), 4);
		server.task = task({ state, note });
		await passes();
		expect(said()).toMatchObject({ message: words, tone, progress: undefined });
		expect(toasts.items).toHaveLength(1);
		expect(api.del).toHaveBeenCalledTimes(1);
	});

	it.each([
		['photo_set_change', '/photo-sets/changes/act/undo', null, 'Undone: Added 4,999 files'],
		[
			'press',
			'/ledger/act/undo-all',
			{ undone: 4990, of: 4999 },
			"4,990 of 4,999 undone. 9 couldn't be undone"
		]
	])('offers the Undo that History has of it (%s)', async (kind, to, answer, words) => {
		await acts.move(all(), 'd-reeds');
		server.task = task({
			state: 'done',
			note: 'Added 4,999 files.',
			undo: { kind, id: 'act' }
		});
		await passes();
		vi.mocked(api.post).mockResolvedValueOnce(answer);
		expect(said()?.action?.label).toBe('Undo');
		said()!.action!.run();
		await vi.advanceTimersByTimeAsync(0);
		expect(api.post).toHaveBeenLastCalledWith(to, {});
		expect(said()?.message).toBe(words);
	});

	it('offers no Undo of what History takes back nowhere', async () => {
		await acts.rate(all(), 4);
		server.task = task({ state: 'done', note: 'Saved the ratings of 4,999 files.' });
		await passes();
		expect(said()?.action).toBeUndefined();
	});

	it('is said to go on where a newer selection of the wall took the place of its own', async () => {
		await acts.rate(all(), 4);
		server.lost = true;
		await passes();
		expect(said()?.message).toContain('Sift is still working on those files');
	});

	it('that failed is said though its toast was dismissed, and one that worked is not', async () => {
		await acts.rate(all(), 4);
		toasts.clear();
		server.task = task({ state: 'failed' });
		await passes();
		expect(said()?.tone).toBe('error');

		await picks.pickEverything();
		await acts.rate(all(), 4);
		toasts.clear();
		server.task = task({ state: 'done' });
		await passes();
		expect(toasts.items).toEqual([]);
	});
});
