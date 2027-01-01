import { aspectOf, justify, scaleRow, type Filled, type JustifyOptions } from './justify';
import type { LaidOutRow, Layable, Wall } from './justify';

interface JoinedShape extends JustifyOptions {
	seam: number;
	first: boolean;
	last: boolean;
}

const STANDS_ALONE = 0.6;

function upwards(items: readonly Layable[], shape: JoinedShape): [LaidOutRow[], number] {
	const rows = justify([...items].reverse(), shape)
		.reverse()
		.map((row) => ({ ...row, tiles: [...row.tiles].reverse() }));
	const top = rows[0];
	if (!top || top.filled) return [rows, 0];
	if (!shape.first) return [rows.slice(1), top.tiles.length];
	const loose = items.slice(0, top.tiles.length);
	const aspects = loose.reduce((total, item) => total + aspectOf(item), 0);
	const fills = (aspects * shape.targetHeight) / shape.containerWidth;
	if (fills >= STANDS_ALONE) return [[scaleRow(loose, aspects, shape), ...rows.slice(1)], 0];
	const under = rows[1];
	if (!under) return [rows, 0];
	const both = items.slice(0, loose.length + under.tiles.length);
	const sum = both.reduce((total, item) => total + aspectOf(item), 0);
	return [[scaleRow(both, sum, shape), ...rows.slice(2)], 0];
}

export function layJoined(items: readonly Layable[], shape: JoinedShape): Filled {
	const [above, skipped] = upwards(items.slice(0, shape.seam), shape);
	const below = justify(items.slice(shape.seam), shape);
	const short = below.at(-1)?.filled === false && !shape.last;
	const rows = [...above, ...(short ? below.slice(0, -1) : below)];
	const used = rows.reduce((total, row) => total + row.tiles.length, 0);
	return { rows, used, full: true, skipped };
}

export function movedSeam(
	before: readonly Layable[],
	seam: number,
	after: readonly Layable[]
): number {
	if (seam === 0) return 0;
	const at = new Map(after.map((item, index) => [item.id, index]));
	for (const item of before.slice(seam)) {
		const now = at.get(item.id);
		if (now !== undefined) return now;
	}
	return after.length;
}

export function lowered(wall: Wall, by: number): Wall {
	if (by === 0) return wall;
	return {
		tiles: wall.tiles.map((tile) => ({ ...tile, y: tile.y + by })),
		height: wall.height + by
	};
}

const MOST_SCREENS_ABOVE = 40;

export function roomAbove(
	offset: number,
	rows: readonly LaidOutRow[],
	rowHeight: number,
	screenHeight: number
): number {
	const tiles = rows.reduce((total, row) => total + row.tiles.length, 0);
	if (offset <= 0 || tiles === 0) return 0;
	const needed = Math.ceil((offset * rows.length) / tiles) * rowHeight;
	return Math.min(needed, screenHeight * MOST_SCREENS_ABOVE);
}
