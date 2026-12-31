/* The size every wall shares, the width a shuffle is walked at, and a file taken off a wall. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { Grid, gridSize, type GridItem } from './grid.svelte';
import { heardWidth, widened } from './shuffle-width';
import { PAGE_SCREENS, SIZE_STEPS } from './justify';

type Answer = Parameters<typeof heardWidth>[1];

const answering = (shuffle_width: number | null) => ({ shuffle_width }) as Answer;
const shuffle = (seed: string) => ({ sort: 'random', seed });

beforeEach(() => {
	localStorage.clear();
	gridSize.step = null;
});

afterEach(() => {
	localStorage.clear();
	gridSize.step = null;
});

describe('the size control', () => {
	it('moves every wall at once, and is remembered', () => {
		const one = new Grid();
		const other = new Grid();

		one.sizeOverride = SIZE_STEPS[2];

		expect(other.sizeOverride).toBe(SIZE_STEPS[2]);
		expect(localStorage.getItem('sift.grid.rowHeight')).toBe(String(SIZE_STEPS[2]));
	});

	it('keeps the size chosen when a wall is handed none', () => {
		const grid = new Grid();
		grid.sizeOverride = SIZE_STEPS[1];

		grid.sizeOverride = null;

		expect(grid.sizeOverride).toBe(SIZE_STEPS[1]);
	});
});

describe('how much one page holds', () => {
	function measured(width: number, height: number): Grid {
		const grid = new Grid();
		grid.sizeOverride = SIZE_STEPS[0];
		grid.containerWidth = width;
		grid.screenHeight = height;
		return grid;
	}

	it('is several screenfuls on an ordinary window', () => {
		const grid = measured(1200, 800);

		expect(grid.pageRows).toBe(grid.rowsPerScreen * PAGE_SCREENS);
	});

	it('is one screenful where the window alone holds more than a page may ask for', () => {
		const grid = measured(20_000, 4000);

		expect(grid.rowsPerScreen).toBeGreaterThan(1);
		expect(grid.pageRows).toBe(grid.rowsPerScreen);
	});
});

describe('the width of a shuffle', () => {
	it('goes with every later ask of the same shuffle, the first one heard standing', () => {
		heardWidth(shuffle('kept'), answering(500));
		heardWidth(shuffle('kept'), answering(900));

		expect(widened(shuffle('kept'))).toEqual({ ...shuffle('kept'), shuffle_width: '500' });
		expect(widened({ sort: 'newest', seed: 'kept' })).toEqual({ sort: 'newest', seed: 'kept' });
		expect(widened(shuffle('never heard'))).toEqual(shuffle('never heard'));
	});

	it('lets go of the oldest shuffle once sixty-four newer ones were heard', () => {
		heardWidth(shuffle('first'), answering(1));
		for (let at = 0; at < 63; at += 1) heardWidth(shuffle(`seed-${at}`), answering(at + 2));
		expect(widened(shuffle('first'))).toHaveProperty('shuffle_width', '1');

		heardWidth(shuffle('one more'), answering(99));

		expect(widened(shuffle('first'))).toEqual(shuffle('first'));
		expect(widened(shuffle('seed-0'))).toHaveProperty('shuffle_width', '2');
		expect(widened(shuffle('one more'))).toHaveProperty('shuffle_width', '99');
	});
});

describe('a file taken off the wall', () => {
	function drawn(): Grid {
		const grid = new Grid();
		grid.items = ['a', 'b', 'c'].map((id) => ({ id }) as GridItem);
		grid.loaded = 3;
		grid.total = 40;
		grid.totalBytes = 900;
		return grid;
	}

	it('goes at once, one fewer in the count, and the size of the rest is no longer said', () => {
		const grid = drawn();

		grid.forget('b');

		expect(grid.items.map((one) => one.id)).toEqual(['a', 'c']);
		expect([grid.loaded, grid.total, grid.totalBytes]).toEqual([2, 39, null]);
	});

	it('keeps which file the page began with, however many go after it', () => {
		const grid = drawn();

		grid.forget('b');
		expect(grid.forgottenFirst).toBeUndefined();
		grid.forget('a');
		grid.forget('c');
		expect(grid.forgottenFirst).toBe('a');
	});

	it('changes nothing where the page does not hold it', () => {
		const grid = drawn();

		grid.forget('elsewhere');

		expect(grid.items).toHaveLength(3);
		expect([grid.loaded, grid.total, grid.totalBytes]).toEqual([3, 40, 900]);
	});
});

describe('a page asked for before the last one landed', () => {
	afterEach(() => vi.restoreAllMocks());

	it('stops the read it replaces, and keeps its own', async () => {
		const signals: AbortSignal[] = [];
		vi.spyOn(api, 'get').mockImplementation((_path, options) => {
			signals.push(options!.signal!);
			return new Promise(() => {});
		});
		const grid = new Grid();

		void grid.loadAt({ tags: 'one' }, { at: 0 });
		void grid.loadAt({ tags: 'two' }, { at: 0 });

		expect(signals.map((one) => one.aborted)).toEqual([true, false]);
	});

	it('says nothing of the one it stopped', async () => {
		vi.spyOn(api, 'get').mockImplementation(
			(_path, options) =>
				new Promise((_, refuse) =>
					options!.signal!.addEventListener('abort', () => refuse(new Error('stopped')))
				)
		);
		const grid = new Grid();

		const first = grid.loadAt({ tags: 'one' }, { at: 0 });
		void grid.loadAt({ tags: 'two' }, { at: 0 });
		await first;

		expect([grid.failed, grid.reading]).toEqual([null, true]);
	});

	it('stops the read on its way when the wall goes, and says nothing', async () => {
		let sent: AbortSignal | undefined;
		vi.spyOn(api, 'get').mockImplementation((_path, options) => {
			sent = options!.signal!;
			return new Promise((_, refuse) =>
				sent!.addEventListener('abort', () => refuse(new Error('stopped')))
			);
		});
		const grid = new Grid();
		const reading = grid.loadAt({}, { at: 0 });

		grid.leave();
		await reading;

		expect([sent?.aborted, grid.failed]).toEqual([true, null]);
	});
});
