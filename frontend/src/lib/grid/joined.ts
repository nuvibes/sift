/*
 * A wall whose pages are joined into one scroll (a phone's). Rows are laid out from a SEAM: down
 * from it for the files after, up from it for the files before, so a page joined at either end
 * leaves every row already drawn as it was.
 */
import { aspectOf, justify, scaleRow, type Filled, type JustifyOptions } from './justify';
import type { LaidOutRow, Layable, Wall } from './justify';

interface JoinedShape extends JustifyOptions {
	/** The first file laid downwards. */
	seam: number;
	/** Whether the first file held is the list's first, and the last its last. */
	first: boolean;
	last: boolean;
}

/** Below this share of a row, what is left over at the top joins the row under it. */
const STANDS_ALONE = 0.6;

/** The rows above the seam, laid upwards, and how many files at the top fill no row yet. */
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

/** Every whole row of the files held; a last row that is short is drawn only at the list's end. */
export function layJoined(items: readonly Layable[], shape: JoinedShape): Filled {
	const [above, skipped] = upwards(items.slice(0, shape.seam), shape);
	const below = justify(items.slice(shape.seam), shape);
	const short = below.at(-1)?.filled === false && !shape.last;
	const rows = [...above, ...(short ? below.slice(0, -1) : below)];
	const used = rows.reduce((total, row) => total + row.tiles.length, 0);
	return { rows, used, full: true, skipped };
}

/** Where the seam stands once the files held are `after`: the first file still there at or below it. */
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

/** The wall with room kept above it for the files not held. */
export function lowered(wall: Wall, by: number): Wall {
	if (by === 0) return wall;
	return {
		tiles: wall.tiles.map((tile) => ({ ...tile, y: tile.y + by })),
		height: wall.height + by
	};
}

/** The most room kept for files above: past what one fling covers, and no more than they need. */
const MOST_SCREENS_ABOVE = 40;

/** About how tall the files before the first one held are, from the rows in hand. */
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
