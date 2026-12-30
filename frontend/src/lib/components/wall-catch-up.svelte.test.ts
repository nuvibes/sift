/* A wall in an order that hangs on opinions re-reads when one moves a file; while this tab's own
   player is open over it, the re-read waits for the player to go, so nothing reorders under it. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

const shown = vi.hoisted(() => ({ state: {} as Record<string, unknown> }));
vi.mock('$app/state', () => ({
	page: {
		get state() {
			return shown.state;
		}
	}
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({})),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));

import { WallCatchUp } from './wall-catch-up.svelte';
import { arrivals, asTheFeed } from '$lib/library/changes.svelte';
import { mini } from '$lib/player/mini.svelte';

let stop: (() => void) | null = null;

/** A catch-up over a wall whose page read is a spy. */
function wall() {
	const loadAt = vi.fn(async () => {});
	const parts = {
		grid: {
			reading: false,
			loading: false,
			fromStart: false,
			joins: false,
			items: [{ id: 'a' }],
			rows: [],
			offset: 0,
			loadAt
		},
		order: { byMeaning: false, fullQuery: {} },
		source: () => ({ anchored: true }),
		media: () => ({ onScreen: new Set(['a']), rearm: vi.fn() }),
		reader: { row: () => 0, still: true, waiting: false, tooMany: false, picking: () => false },
		shown: { view: { top: 0 }, height: 900 },
		remember: vi.fn()
	};
	let made: WallCatchUp | null = null;
	stop = $effect.root(() => {
		made = new WallCatchUp(parts as unknown as ConstructorParameters<typeof WallCatchUp>[0]);
	});
	flushSync();
	return { current: made as unknown as WallCatchUp, loadAt };
}

afterEach(() => {
	stop?.();
	stop = null;
	mini.close();
	shown.state = {};
});

describe('an opinion that moves a file', () => {
	it('re-reads the page immediately with no player over the wall', () => {
		const { current, loadAt } = wall();
		current.opinionMoved();
		expect(loadAt).toHaveBeenCalledTimes(1);
	});

	it('waits while the corner panel is open, and re-reads once it closes', () => {
		const { current, loadAt } = wall();
		mini.open({ id: 'x', mediaType: 'video' }, { width: 1400, height: 900 });
		flushSync();

		current.opinionMoved();
		flushSync();
		expect(loadAt, 'the wall reordered under the player').not.toHaveBeenCalled();

		mini.close();
		flushSync();
		expect(loadAt, 'the held re-read was never made').toHaveBeenCalledTimes(1);
	});

	it('waits while the popout is open over the wall', () => {
		const { current, loadAt } = wall();
		shown.state = { asset: 'x' };

		current.opinionMoved();
		expect(loadAt).not.toHaveBeenCalled();
	});
});

describe('a first file taken off at the press', () => {
	it('anchors the re-read, so a delete that was refused puts it back where it was', () => {
		const { current, loadAt } = wall();
		const grid = (current as unknown as { wall: { grid: Record<string, unknown> } }).wall.grid;
		grid.forgottenFirst = 'z';
		current.catchUp();
		expect(loadAt).toHaveBeenCalledWith(
			{},
			{ from: 'z', near: 0 },
			{ quiet: true, fetches: false, taken: false }
		);
	});
});

describe('the files before a page read from the start', () => {
	const view = { top: 450 };

	function further(row = 3) {
		const made = wall();
		type Part = Record<string, unknown>;
		const parts = (made.current as unknown as { wall: { grid: Part; reader: Part } }).wall;
		Object.assign(parts.grid, { fromStart: true, offset: 70, pageSize: 50 });
		Object.assign(parts.reader, { row: () => row });
		return { ...made, grid: parts.grid, reader: parts.reader };
	}

	it('are asked for a page at a time as the top nears, and all the way from the top', () => {
		const { current, loadAt } = further();
		current.letThemIn({ top: 2250 });
		expect(loadAt, 'asked for far from the top').not.toHaveBeenCalled();
		current.letThemIn(view);
		expect(loadAt).toHaveBeenLastCalledWith({}, { at: 20 }, { quiet: true, fetches: true });

		stop?.();
		const top = further(0);
		top.current.letThemIn(view);
		expect(top.loadAt.mock.lastCall?.slice(1)).toEqual([
			{ at: 0 },
			{ quiet: true, fetches: true, taken: false }
		]);
	});

	it('are asked for once from one place, however the answer went', () => {
		const { current, loadAt, grid } = further();
		current.letThemIn(view);
		current.letThemIn(view);
		expect(loadAt).toHaveBeenCalledTimes(1);
		grid.offset = 20;
		current.letThemIn(view);
		expect(loadAt).toHaveBeenCalledTimes(2);
	});

	it.each([
		['a page is on its way', 'grid', { reading: true }],
		['tiles may not be put in', 'reader', { still: false }],
		['they would push off what is picked', 'reader', { tooMany: true }],
		['it is a later page', 'grid', { fromStart: false }],
		['the wall joins its own pages', 'grid', { joins: true }],
		['there are none', 'grid', { offset: 0 }]
	] as const)('are not asked for while %s', (_why, of, what) => {
		const parts = further();
		Object.assign(parts[of], what);
		parts.current.letThemIn(view);
		expect(parts.loadAt).not.toHaveBeenCalled();
	});
});

describe('several bells in one live message', () => {
	it('are one read, and a bell in a later turn is another', async () => {
		const { current, loadAt } = wall();
		// `library` and `arrivals` in one message: a read asked after both covers each.
		current.catchUp();
		current.catchUp();
		expect(loadAt, 'one message read the page twice').toHaveBeenCalledTimes(1);

		await new Promise((done) => setTimeout(done, 0));
		current.catchUp();
		expect(loadAt).toHaveBeenCalledTimes(2);
	});
});

describe("the feed's bells while an import rings them every second", () => {
	it('read the page once in each ten seconds, and a write of this tab immediately', async () => {
		vi.useFakeTimers();
		try {
			const { current, loadAt } = wall();
			for (let second = 0; second < 60; second += 1) {
				asTheFeed(() => arrivals.changed());
				flushSync();
				await vi.advanceTimersByTimeAsync(1000);
			}
			expect(loadAt.mock.calls.length).toBeGreaterThanOrEqual(6);
			expect(loadAt.mock.calls.length, 'the page was read for every bell').toBeLessThanOrEqual(7);

			const before = loadAt.mock.calls.length;
			current.pace.now();
			expect(loadAt).toHaveBeenCalledTimes(before + 1);
		} finally {
			vi.useRealTimers();
		}
	});
});
