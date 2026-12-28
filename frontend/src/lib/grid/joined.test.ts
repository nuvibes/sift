/* The arithmetic of a wall whose pages are joined: rows from a seam, both ways. */
import { describe, expect, it } from 'vitest';
import { layJoined, lowered, movedSeam, roomAbove } from './joined';
import { justify, wallOf, type Layable } from './justify';

const SHAPE = { containerWidth: 400, targetHeight: 120, gutter: 8 };
const file = (n: number): Layable => ({
	id: `a${n}`,
	width: [16, 9, 4, 1][n % 4],
	height: [9, 16, 3, 1][n % 4]
});
const files = (from: number, to: number) =>
	Array.from({ length: to - from }, (_u, i) => file(from + i));
const ids = (rows: { tiles: { id: string }[] }[]) => rows.map((row) => row.tiles.map((t) => t.id));
const lay = (items: Layable[], seam: number, first: boolean, last: boolean) =>
	layJoined(items, { ...SHAPE, seam, first, last });

describe('rows from a seam', () => {
	it('leaves every row already drawn as it was when files join at either end', () => {
		const middle = ids(lay(files(40, 80), 0, false, false).rows);
		const after = ids(lay(files(40, 120), 0, false, false).rows);
		expect(after.slice(0, middle.length)).toEqual(middle);
		const both = ids(lay(files(10, 120), 30, false, false).rows);
		expect(both.slice(-after.length)).toEqual(after);
	});

	it('draws every file in order, less those of a row that is not whole at an unfinished end', () => {
		const items = files(10, 120);
		const { rows, used, skipped } = lay(items, 30, false, false);
		expect(ids(rows).flat()).toEqual(items.slice(skipped, skipped + used).map((one) => one.id));
		for (const row of rows) {
			const wide = row.tiles.reduce((sum, tile) => sum + tile.width, 0);
			expect(wide + SHAPE.gutter * (row.tiles.length - 1)).toBeCloseTo(SHAPE.containerWidth, 0);
		}
	});

	it('draws every file there is once both ends belong to the list', () => {
		for (let seam = 0; seam < 24; seam += 1) {
			const { rows, skipped } = lay(files(0, 60), seam, true, true);
			expect(skipped).toBe(0);
			expect(ids(rows).flat()).toEqual(files(0, 60).map((one) => one.id));
		}
	});

	it('joins a first file too narrow for a row of its own to the row under it', () => {
		const wide = files(0, 5).map((one) => ({ ...one, width: 16, height: 9 }));
		const { rows, skipped } = lay(wide, 3, true, true);
		expect(skipped).toBe(0);
		expect(ids(rows)).toEqual([
			['a0', 'a1', 'a2'],
			['a3', 'a4']
		]);
		expect(rows[0].height).toBeLessThan(rows[1].height);
		const across = rows[0].tiles.reduce((sum, tile) => sum + tile.width, 0);
		expect(across + 2 * SHAPE.gutter).toBe(SHAPE.containerWidth);
	});

	it('is the ordinary layout with no files before the seam', () => {
		expect(lay(files(0, 60), 0, true, true).rows).toEqual(justify(files(0, 60), SHAPE));
	});
});

describe('the seam when the files held change', () => {
	const held = files(0, 10);

	it('follows the file it stood at, or the next one still there', () => {
		expect(movedSeam(held, 0, files(3, 10))).toBe(0);
		expect(movedSeam(held, 4, [{ ...file(99) }, ...held])).toBe(5);
		expect(
			movedSeam(
				held,
				4,
				held.filter((one) => one.id !== 'a4')
			)
		).toBe(4);
		expect(movedSeam(held, 4, files(0, 3))).toBe(3);
	});
});

describe('the room over the first file held', () => {
	const rows = justify(files(0, 60), SHAPE);

	it('is none at the start, about what the files need, and never more than forty screens', () => {
		expect(roomAbove(0, rows, 128, 640)).toBe(0);
		expect(roomAbove(50, [], 128, 640)).toBe(0);
		const near = roomAbove(60, rows, 128, 640);
		expect(near).toBe(rows.length * 128);
		expect(roomAbove(90_000, rows, 128, 640)).toBe(640 * 40);
	});

	it('moves the whole wall down by as much', () => {
		const wall = wallOf(rows, 8, 0);
		expect(lowered(wall, 0)).toBe(wall);
		const down = lowered(wall, 500);
		expect(down.height).toBe(wall.height + 500);
		expect(down.tiles.map((tile) => tile.y - 500)).toEqual(wall.tiles.map((tile) => tile.y));
	});
});
