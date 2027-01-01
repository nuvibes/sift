import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SIZE_STEPS } from './justify';

const KEY = 'sift.grid.rowHeight';

async function freshGrid() {
	vi.resetModules();
	const { Grid } = await import('./grid.svelte');
	return new Grid();
}

beforeEach(() => localStorage.clear());
afterEach(() => {
	vi.restoreAllMocks();
	localStorage.clear();
});

describe('the size a new screen starts at', () => {
	it('is the breakpoint default when nothing has been chosen', async () => {
		const grid = await freshGrid();

		expect(grid.sizeOverride).toBeNull();
	});

	it('and the remembered one when it has', async () => {
		localStorage.setItem(KEY, String(SIZE_STEPS[2]));

		const grid = await freshGrid();

		expect(grid.sizeOverride).toBe(SIZE_STEPS[2]);
	});

	it('refusing a height no notch on the slider corresponds to', async () => {
		localStorage.setItem(KEY, '199');

		const grid = await freshGrid();

		expect(grid.sizeOverride).toBeNull();
	});

	it('and refusing something that is not a number at all', async () => {
		localStorage.setItem(KEY, 'large please');

		const grid = await freshGrid();

		expect(grid.sizeOverride).toBeNull();
	});
});

describe('choosing a size', () => {
	it('writes it down, so the next screen starts there', async () => {
		vi.resetModules();
		const { rememberSize } = await import('./grid.svelte');

		rememberSize(SIZE_STEPS[3]);

		expect(localStorage.getItem(KEY)).toBe(String(SIZE_STEPS[3]));
		expect((await freshGrid()).sizeOverride).toBe(SIZE_STEPS[3]);
	});

	it('and does not throw when the browser will not store anything', async () => {
		vi.resetModules();
		const { rememberSize } = await import('./grid.svelte');
		vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
			throw new Error('quota');
		});

		expect(() => rememberSize(SIZE_STEPS[1])).not.toThrow();
	});

	it('and starts at the default when even reading is refused', async () => {
		vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
			throw new Error('blocked');
		});

		expect((await freshGrid()).sizeOverride).toBeNull();
	});
});

describe('a row the screen is no longer about', () => {
	function row(id: string, favorite: boolean) {
		return {
			id,
			media_type: 'video',
			width: 1920,
			height: 1080,
			duration_ms: 1000,
			favorite,
			pinned: false,
			rating: null,
			concealed: false,
			thumb: true,
			preview: false,
			verdict: null,
			art: null,
			original_filename: `${id}.mp4`,
			hidden: false,
			hidden_here: false,
			shared: false,
			shared_here: false,
			restricted: false,
			restricted_here: false,
			guests_off: false,
			unreachable: false,
			views: 0,
			resume_ms: null,
			o_count: 0,
			left_out: null,
			swap_refused: false
		};
	}

	async function gridOf(...items: ReturnType<typeof row>[]) {
		const grid = await freshGrid();
		grid.items = items;
		grid.total = items.length;
		return grid;
	}

	it('leaves immediately, and takes the total with it', async () => {
		const grid = await gridOf(row('a', true), row('b', true));

		grid.setState('a', { favorite: false, rating: null }, (item) => item.favorite);

		expect(grid.items.map((item) => item.id)).toEqual(['b']);
		expect(grid.total).toBe(1);
	});

	it('stays when it still belongs', async () => {
		const grid = await gridOf(row('a', true));

		grid.setState('a', { favorite: true, rating: 4 }, (item) => item.favorite);

		expect(grid.items).toHaveLength(1);
		expect(grid.items[0].rating).toBe(4);
		expect(grid.total).toBe(1);
	});

	it('and stays on a screen that asks no such question', async () => {
		const grid = await gridOf(row('a', true));

		grid.setState('a', { favorite: false, rating: null });

		expect(grid.items).toHaveLength(1);
		expect(grid.items[0].favorite).toBe(false);
		expect(grid.total).toBe(1);
	});

	it('never takes the total below zero', async () => {
		const grid = await gridOf(row('a', true));
		grid.total = 0;

		grid.setState('a', { favorite: false, rating: null }, (item) => item.favorite);

		expect(grid.total).toBe(0);
	});
});

describe('the stretch a row names when it is opened', () => {
	async function stretch() {
		vi.resetModules();
		const { stretchOf } = await import('./grid.svelte');
		return stretchOf;
	}

	it('is nothing at all for a row that IS its file', async () => {
		const stretchOf = await stretch();

		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		expect(stretchOf({ whole: true, start_ms: 0, end_ms: 2_202 } as any)).toEqual({});
	});

	it('is the two ends for a MARK, which is a piece of something longer', async () => {
		const stretchOf = await stretch();

		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		expect(stretchOf({ whole: false, start_ms: 4_371, end_ms: 6_573 } as any)).toEqual({
			at: 4_371,
			until: 6_573
		});
	});

	it('is nothing for an ordinary file, which names no stretch and has no such field', async () => {
		const stretchOf = await stretch();

		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		expect(stretchOf({ id: 'a1' } as any)).toEqual({ at: undefined, until: undefined });
	});
});

describe('a wall whose rows carry a name', () => {
	it('counts the line under each row when it fits whole rows to a screen', async () => {
		vi.resetModules();
		const { Grid, LOOP_SOURCE, ASSET_SOURCE } = await import('./grid.svelte');
		const { CAPTION_HEIGHT } = await import('./justify');
		const named = new Grid(LOOP_SOURCE);
		const files = new Grid(ASSET_SOURCE);
		for (const grid of [named, files]) {
			grid.containerWidth = 1200;
			grid.screenHeight = 2000;
		}

		expect(named.caption).toBe(CAPTION_HEIGHT);
		expect(files.caption).toBe(0);
		const used = (grid: typeof named) =>
			grid.rowsPerScreen * (grid.rowHeight + grid.caption) + (grid.rowsPerScreen - 1) * grid.gutter;
		expect(used(named)).toBeLessThanOrEqual(2000);
		expect(used(files)).toBeLessThanOrEqual(2000);
	});

	it('takes the line on a wall of files asked why each was left out, and only there', async () => {
		vi.resetModules();
		const { Grid, ASSET_SOURCE } = await import('./grid.svelte');
		const { CAPTION_HEIGHT } = await import('./justify');
		const { asksWhyLeftOut } = await import('$lib/library/left-out');

		const asked = new Grid(ASSET_SOURCE);
		asked.leftOutAsked = asksWhyLeftOut({ left_out: 'thumbnails' });
		expect(asked.caption).toBe(CAPTION_HEIGHT);

		const typed = new Grid(ASSET_SOURCE);
		expect(typed.caption).toBe(0);
		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		typed.items = [{ id: 'a1', left_out: "The file wouldn't open." } as any];
		expect(typed.caption).toBe(CAPTION_HEIGHT);

		expect(asksWhyLeftOut({ left_out: '-thumbnails' })).toBe(false);
		expect(asksWhyLeftOut({ tags: 'beach' })).toBe(false);
		const plain = new Grid(ASSET_SOURCE);
		// eslint-disable-next-line @typescript-eslint/no-explicit-any
		plain.items = [{ id: 'a1', left_out: null } as any];
		expect(plain.caption).toBe(0);
	});
});

describe('what every row of a wall is by definition', () => {
	it('says Favorites is the hearted files and Loops the files with a Loop', async () => {
		const { FAVORITES_SOURCE, LOOP_SOURCE, ASSET_SOURCE } = await import('./grid.svelte');

		expect(FAVORITES_SOURCE.files).toEqual({ fav: 'yes' });
		expect(LOOP_SOURCE.files).toEqual({ loops: 'any' });
		expect(ASSET_SOURCE.files, 'Browse leaves out no column').toBeUndefined();
	});
});
