/* A cell that carries a Loop: it starts at the Loop's start, goes round at its end whatever the
 * end rule says, moves between Loops of one file by a seek, and falls back to its filter when the
 * Loop is gone. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { Cell } from './cell.svelte';
import { handedLoops, type Plays } from './plays';

function file(id: string) {
	return {
		id,
		media_type: 'video',
		duration_ms: 60_000,
		thumb: true,
		art: null,
		original_filename: `${id}.mp4`,
		favorite: false,
		rating: null,
		concealed: false,
		width: 1920,
		height: 1080
	};
}

const LOOPS: Record<string, unknown> = {
	l1: { id: 'l1', asset_id: 'v1', name: 'the wave', start_ms: 5000, end_ms: 9000 },
	l2: { id: 'l2', asset_id: 'v1', name: null, start_ms: 20_000, end_ms: 24_000 },
	l3: { id: 'l3', asset_id: 'v2', name: 'second pass', start_ms: 1000, end_ms: 3000 }
};

let filtered: string[] = [];
let planned: string[] = [];

beforeEach(() => {
	filtered = [];
	planned = [];
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/assets') return { items: filtered.map(file), total: filtered.length };
		const [, kind, id] = path.split('/');
		if (kind === 'loops') {
			if (LOOPS[id] === undefined) throw new ApiError(404, 'not found');
			return LOOPS[id];
		}
		if (id === 'gone') throw new ApiError(404, 'not found');
		return file(id);
	});
	vi.spyOn(api, 'post').mockImplementation(async (path: string) => {
		planned.push(path.split('/')[2]);
		return { route: 'direct', streamable: true, url: '/stream', reason: '' };
	});
});

async function handed(...ids: string[]): Promise<Cell> {
	const cell = new Cell();
	await cell.playList(handedLoops(ids));
	return cell;
}

function carriedLoop(cell: Cell): string | null {
	const plays = cell.plays;
	return plays?.kind === 'loop' ? plays.loop.id : null;
}

describe('a cell handed a Loop', () => {
	it("plays the Loop's file from the Loop's start, with its ends armed", async () => {
		const cell = await handed('l1');

		expect(cell.playing?.id).toBe('v1');
		expect(carriedLoop(cell)).toBe('l1');
		expect([cell.loop.a, cell.loop.b]).toEqual([5, 9]);
		expect(cell.loop.owns('v1')).toBe(true);
		expect(cell.resumeAt, 'the file would start at its top, not at the Loop').toBe(5);
		expect(planned, 'the plan is asked of the file, never of the Loop').toEqual(['v1']);
	});

	it("says the Loop's name where it has one, else the file's", async () => {
		expect((await handed('l1')).title).toBe('the wave');
		expect((await handed('l2')).title).toBe('v1.mp4');
	});

	it.each(['once', 'loop_one', 'loop_all'] as const)(
		'goes round at its end under %s, and does not move on',
		async (rule) => {
			const cell = await handed('l1', 'l3');
			cell.endBehaviour = rule;
			const replay = vi.fn();
			cell.replay = replay;

			await cell.ended();

			expect(replay).toHaveBeenCalledTimes(1);
			expect(carriedLoop(cell), 'the cell left its Loop at the end').toBe('l1');
			expect(cell.state).toBe('ready');
		}
	);

	it('plays the file on once its marks are cleared, under the end rule again', async () => {
		const cell = await handed('l1');
		cell.endBehaviour = 'once';
		const replay = vi.fn();
		cell.replay = replay;

		cell.loop.clear();
		expect(cell.plays).toMatchObject({ kind: 'file', file: { id: 'v1' } });
		await cell.ended();

		expect(replay).not.toHaveBeenCalled();
		expect(cell.state).toBe('stopped');
	});

	it("lets the Loop's ends go when the cell is given a filter and meets the same file", async () => {
		const cell = await handed('l1');
		filtered = ['v1'];

		cell.narrowTo(new URLSearchParams('q=waves'), { playing: false });
		await vi.waitFor(() => expect(cell.listed).toBe(false));
		await vi.waitFor(() => expect(cell.playing?.id).toBe('v1'));

		expect(cell.plays?.kind).toBe('file');
		expect(cell.loop.running, 'the file was left going round a Loop it no longer carries').toBe(
			false
		);
	});

	it('takes a filter now, since a Loop has no end to wait for', async () => {
		const cell = await handed('l1');
		filtered = ['a'];

		cell.narrowTo(new URLSearchParams('q=waves'));

		expect(cell.narrowingWaits, 'the filter waits for an end that never comes').toBe(false);
		await vi.waitFor(() => expect(cell.playing?.id).toBe('a'));
	});

	it('leaves no start behind on a file that is not a video', async () => {
		const still = { ...file('v1'), media_type: 'gif' };
		const cell = new Cell();
		cell.mediaKind = 'all';

		await cell.takeOver(cell.saved, {
			kind: 'loop',
			file: still,
			loop: { id: 'l1', name: null, from: 5, to: 9 }
		});

		expect(cell.resumeAt, 'a start nobody takes would land on the next file').toBeNull();
	});

	it('is told apart from its file and from another Loop of it', async () => {
		const cell = await handed('l1');
		expect(cell.holds).toBe('loop:l1');

		const beside = new Cell();
		beside.elsewhere = () => new Set(['loop:l1']);
		await beside.playList(handedLoops(['l1', 'l2']));
		expect(carriedLoop(beside), 'two cells showed the same Loop').toBe('l2');

		const besideTheFile = new Cell();
		besideTheFile.elsewhere = () => new Set(['v1']);
		await besideTheFile.playList(handedLoops(['l1', 'l2']));
		expect(carriedLoop(besideTheFile), 'a Loop was stepped over for its file').toBe('l1');
	});
});

describe('moving between Loops', () => {
	it('goes to the next handed Loop on Next, and round the list after the last', async () => {
		const cell = await handed('l1', 'l3');

		await cell.advance();
		expect(carriedLoop(cell)).toBe('l3');
		expect(cell.playing?.id).toBe('v2');
		expect([cell.loop.a, cell.loop.b]).toEqual([1, 3]);

		await cell.advance();
		expect(carriedLoop(cell)).toBe('l1');
	});

	it('reaches another Loop of the same file by a seek, not a reload', async () => {
		const cell = await handed('l1', 'l2');
		// The element took the start, as the view does once it knows the file's length.
		cell.resumeAt = null;
		const seek = vi.fn();
		const replay = vi.fn();
		cell.seek = seek;
		cell.replay = replay;

		await cell.advance();

		expect(carriedLoop(cell)).toBe('l2');
		expect(seek).toHaveBeenCalledWith(20);
		expect(replay).not.toHaveBeenCalled();
		expect(cell.resumeAt, 'a start left behind would land on the next file').toBeNull();
		expect([cell.loop.a, cell.loop.b]).toEqual([20, 24]);
	});

	it('leaves the start for the element where none holds the file yet', async () => {
		const cell = await handed('l1', 'l2');
		cell.resumeAt = null;

		await cell.advance();

		expect(cell.resumeAt).toBe(20);
	});

	it('starts the element again when the file had played to its end', async () => {
		const cell = await handed('l1', 'l2');
		cell.resumeAt = null;
		cell.loop.clear();
		const seek = vi.fn();
		const replay = vi.fn();
		cell.seek = seek;
		cell.replay = replay;

		await cell.ended();

		expect(carriedLoop(cell)).toBe('l2');
		expect(replay, 'an ended element is paused: a seek alone leaves it still').toHaveBeenCalled();
		expect(seek).not.toHaveBeenCalled();
	});

	it('finds another handed Loop on Randomize, never a file', async () => {
		const cell = await handed('l1', 'l3');
		const before = cell.holds;
		// A shuffle that keeps the order, so the Loop on screen would come first again.
		const random = vi.spyOn(Math, 'random').mockReturnValue(0.99);

		await cell.somethingElse();
		random.mockRestore();

		expect(cell.holds).not.toBe(before);
		expect(cell.plays?.kind).toBe('loop');
	});

	it('hands a copy the list from the Loop after its own', async () => {
		const cell = await handed('l1', 'l3');

		expect(cell.listAfter).toEqual(handedLoops(['l3', 'l1']));
	});
});

describe('a Loop taken up again', () => {
	const saved = new Cell().saved;

	async function one(id: string): Promise<Plays> {
		const cell = await handed(id);
		return cell.plays as Plays;
	}

	it('keeps where it had reached inside the stretch', async () => {
		const cell = new Cell();
		await cell.takeOver(saved, await one('l1'), 7);

		expect(carriedLoop(cell)).toBe('l1');
		expect(cell.resumeAt).toBe(7);
	});

	it("starts at the Loop's start from a place outside the stretch", async () => {
		const cell = new Cell();
		await cell.takeOver(saved, await one('l1'), 30);

		expect(cell.resumeAt).toBe(5);
	});

	it('asks the server for the Loop by id after a reload', async () => {
		const cell = new Cell();

		await cell.resumeOn(saved, { kind: 'loop', id: 'l3' }, 2);

		expect(carriedLoop(cell)).toBe('l3');
		expect(cell.playing?.id).toBe('v2');
		expect(cell.resumeAt).toBe(2);
	});

	it('finds its own from its filter when the Loop was deleted', async () => {
		filtered = ['a'];
		const cell = new Cell();

		await cell.resumeOn(saved, { kind: 'loop', id: 'deleted' }, 2);

		expect(cell.playing?.id).toBe('a');
		expect(cell.plays?.kind).toBe('file');
		expect(cell.state).toBe('ready');
	});

	it('steps over a handed Loop that is gone, as it does a handed file', async () => {
		const cell = await handed('deleted', 'l3');

		expect(carriedLoop(cell)).toBe('l3');
	});
});
