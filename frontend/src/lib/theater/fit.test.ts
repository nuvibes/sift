import { describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Cell } from './cell.svelte';
import { ASSUMED, feedHeight, wallAspect } from './fit';
import { layout, type Shape } from './layouts';

const WINDOW = { width: 1600, height: 800 };
const PORTRAIT = 1080 / 1920;
const LANDSCAPE = 1920 / 1080;
const GAP = 8;

const shapeOf = (id: string): Shape => layout(id).shape;

describe('how tall a row of feeds is', () => {
	it('gives the whole height to portrait feeds, which fit across easily', () => {
		const tall = feedHeight(shapeOf('side_by_side'), WINDOW, [PORTRAIT, PORTRAIT], GAP);
		expect(tall).toBe(800);
	});

	it('brings the row down when the feeds would be wider than the wall', () => {
		const tall = feedHeight(shapeOf('side_by_side'), WINDOW, [LANDSCAPE, LANDSCAPE], GAP);
		expect(tall).not.toBeNull();
		expect(tall!).toBeLessThan(800);
		expect(tall! * LANDSCAPE * 2 + GAP).toBeCloseTo(WINDOW.width, 0);
	});

	it('fills the wall with two wide feeds and an upright one, leaving no room to spare', () => {
		const shapes = [LANDSCAPE, LANDSCAPE, PORTRAIT];
		const tall = feedHeight(
			shapeOf('side_by_side_by_side'),
			{ width: 1600, height: 900 },
			shapes,
			GAP
		)!;
		const across = shapes.reduce((sum, shape) => sum + tall * shape, 2 * GAP);
		expect(across).toBeCloseTo(1600, 0);
	});

	it('splits the height between rows, and the gaps between them', () => {
		const tall = feedHeight(shapeOf('grid'), WINDOW, [PORTRAIT, PORTRAIT, PORTRAIT, PORTRAIT], GAP);
		expect(tall).toBe((800 - GAP) / 2);
	});

	it('sizes a column by the WIDEST thing in it, so the columns stay straight', () => {
		const narrow = { width: 700, height: 800 };
		const mixed = feedHeight(
			shapeOf('grid'),
			narrow,
			[LANDSCAPE, PORTRAIT, PORTRAIT, PORTRAIT],
			GAP
		);
		const allPortrait = feedHeight(
			shapeOf('grid'),
			narrow,
			[PORTRAIT, PORTRAIT, PORTRAIT, PORTRAIT],
			GAP
		);
		expect(mixed).not.toBeNull();
		expect(mixed!).toBeLessThan(allPortrait!);
	});

	it('leaves what it cannot use at the SIDES rather than stretching into it', () => {
		const roomy = { width: 2400, height: 800 };
		const four = [PORTRAIT, PORTRAIT, PORTRAIT, PORTRAIT];
		const tall = feedHeight(shapeOf('grid'), roomy, four, GAP);
		expect(tall, 'the wall grew its feeds to reach the outside edges').toBe((800 - GAP) / 2);
		const across = tall! * PORTRAIT * 2 + GAP;
		expect(across).toBeLessThan(roomy.width);
	});

	it('assumes a shape for a feed that has not said, rather than collapsing it', () => {
		const guessed = feedHeight(shapeOf('side_by_side'), WINDOW, [null, null], GAP);
		const said = feedHeight(shapeOf('side_by_side'), WINDOW, [ASSUMED, ASSUMED], GAP);
		expect(guessed).toBe(said);
	});

	it('says nothing at all until the wall has been measured', () => {
		expect(feedHeight(shapeOf('grid'), { width: 0, height: 800 }, [PORTRAIT], GAP)).toBeNull();
		expect(feedHeight(shapeOf('grid'), { width: 1600, height: 0 }, [PORTRAIT], GAP)).toBeNull();
	});

	it('keeps a spanning cell from pushing out every column it covers', () => {
		const wide: Shape = {
			rows: 2,
			cols: 2,
			slots: [
				{ row: 0, col: 0, rowSpan: 1, colSpan: 2 },
				{ row: 1, col: 0, rowSpan: 1, colSpan: 1 },
				{ row: 1, col: 1, rowSpan: 1, colSpan: 1 }
			]
		};
		const narrow = { width: 700, height: 800 };
		const rowTall = (narrow.height - GAP) / 2;
		const spread = (rowTall * LANDSCAPE - GAP) / 2;
		const column = Math.max(spread, rowTall * PORTRAIT);
		const wanted = rowTall * ((narrow.width - GAP) / (column * 2));

		expect(feedHeight(wide, narrow, [LANDSCAPE, PORTRAIT, PORTRAIT], GAP)).toBeCloseTo(wanted, 4);
	});
});

describe('a wall laid out from real cells, with a shape chosen on one', () => {
	async function playing(what: { width: number; height: number }) {
		const cell = new Cell();
		vi.spyOn(api, 'get').mockResolvedValue({
			items: [{ id: 'a', media_type: 'video', duration_ms: 1000, thumb: true, ...what }],
			total: 1
		});
		vi.spyOn(api, 'post').mockResolvedValue({
			route: 'direct',
			streamable: true,
			url: '/stream',
			reason: '',
			scale_height: null,
			resume_ms: null
		});
		await cell.restart();
		return cell;
	}

	it('sizes the row from the shape a cell was HELD to, not the shape of its file', async () => {
		const landscape = { width: 1920, height: 1080 };
		const two = [await playing(landscape), await playing(landscape)];
		const asFilmed = feedHeight(shapeOf('side_by_side'), WINDOW, [two[0].shape, two[1].shape], GAP);

		two[1].aspect = 'tall';
		const held = feedHeight(shapeOf('side_by_side'), WINDOW, [two[0].shape, two[1].shape], GAP);

		expect(asFilmed).not.toBeNull();
		expect(held).not.toBeNull();
		expect(
			held!,
			'the chosen shape never reached the layout, so the wall is still sized for the file'
		).toBeGreaterThan(asFilmed!);
		expect(held! * LANDSCAPE + held! * (9 / 16) + GAP).toBeCloseTo(WINDOW.width, 0);
	});

	it('assumes the commonest shape for a Dynamic cell with nothing playing yet', () => {
		const empty = new Cell();
		expect(empty.shape).toBeNull();
		expect(feedHeight(shapeOf('side_by_side'), WINDOW, [empty.shape, empty.shape], GAP)).toBe(
			feedHeight(shapeOf('side_by_side'), WINDOW, [ASSUMED, ASSUMED], GAP)
		);
	});
});

describe('the shape the whole wall comes out as', () => {
	it('answers nothing while no cell has said what it is playing', () => {
		expect(wallAspect(shapeOf('grid'), [null, null, null, null])).toBeNull();
	});

	it('is twice as wide as one feed when two sit side by side', () => {
		expect(wallAspect(shapeOf('side_by_side'), [LANDSCAPE, LANDSCAPE])).toBeCloseTo(
			LANDSCAPE * 2,
			6
		);
	});

	it('is the same as one feed when four of them make a square', () => {
		expect(wallAspect(shapeOf('grid'), [PORTRAIT, PORTRAIT, PORTRAIT, PORTRAIT])).toBeCloseTo(
			PORTRAIT,
			6
		);
	});

	it('takes the WIDEST feed in each column, as the wall itself does', () => {
		const mixed = wallAspect(shapeOf('grid'), [LANDSCAPE, PORTRAIT, PORTRAIT, PORTRAIT]);
		const narrow = wallAspect(shapeOf('grid'), [PORTRAIT, PORTRAIT, PORTRAIT, PORTRAIT]);
		expect(mixed).not.toBeNull();
		expect(mixed!, 'a landscape feed did not widen the column it is in').toBeGreaterThan(narrow!);
		expect(mixed!).toBeCloseTo((LANDSCAPE + PORTRAIT) / 2, 6);
	});

	it('assumes the commonest shape for a cell that has not said, rather than dropping it', () => {
		expect(wallAspect(shapeOf('side_by_side'), [LANDSCAPE, null])).toBeCloseTo(
			LANDSCAPE + ASSUMED,
			6
		);
	});
});
