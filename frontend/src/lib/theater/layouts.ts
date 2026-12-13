import type { components } from '$lib/api/schema';
/* The shape of a wall: a grid, and where each cell sits in it. Adding a feed walks the ladder
 * (`grown`) so a wall is always one the picker offers; every function here is pure. */

/** Where one cell sits: its top-left corner, and how many tracks it covers. All from zero. */
interface Slot {
	row: number;
	col: number;
	rowSpan: number;
	colSpan: number;
}

/** A wall: a grid that size, holding those cells in that order. */
export type Shape = Omit<components['schemas']['ShapeBody'], 'slots'> & { slots: Slot[] };

/** Which way a feed puts another; the ladder ignores it, but a gesture may name a side. */
export type Direction = 'left' | 'right' | 'up' | 'down';

export type LayoutId = 'single' | 'side_by_side' | 'stacked' | 'side_by_side_by_side' | 'grid';

export interface Layout {
	id: LayoutId;
	label: string;
	/** What the label's letter stands for, shown when a row is pointed at. */
	tooltip?: string;
	shape: Shape;
}

function at(row: number, col: number, rowSpan = 1, colSpan = 1): Slot {
	return { row, col, rowSpan, colSpan };
}

/* Named rows by columns, except the two pairs: (P) side by side for portrait, (L) stacked for
landscape. */
export const LAYOUTS: readonly Layout[] = [
	/* A cell is a run, so a wall of one is a channel playing whatever a filter matches. */
	{ id: 'single', label: 'Grid 1x1', shape: { rows: 1, cols: 1, slots: [at(0, 0)] } },
	{
		id: 'side_by_side',
		label: 'Grid 1x2 (P)',
		tooltip: 'Portrait',
		shape: { rows: 1, cols: 2, slots: [at(0, 0), at(0, 1)] }
	},
	{
		id: 'side_by_side_by_side',
		label: 'Grid 1x3',
		shape: { rows: 1, cols: 3, slots: [at(0, 0), at(0, 1), at(0, 2)] }
	},
	{
		id: 'stacked',
		label: 'Grid 1x2 (L)',
		tooltip: 'Landscape',
		shape: { rows: 2, cols: 1, slots: [at(0, 0), at(1, 0)] }
	},
	{
		id: 'grid',
		label: 'Grid 2x2',
		shape: { rows: 2, cols: 2, slots: [at(0, 0), at(0, 1), at(1, 0), at(1, 1)] }
	}
];

/**
 * The most cells a wall may hold, and so the most videos it streams at a time: the largest layout's.
 * A browser opens about six connections to one server, so a wall past that queues every request.
 */
export const MOST_CELLS = 4;

/* Three side by side: a wall of one is a player with extra steps. */
export const OPENING: Shape = { rows: 1, cols: 3, slots: [at(0, 0), at(0, 1), at(0, 2)] };

/** One layout by name, falling back by name to `OPENING`'s, never to the list's first. */
export function layout(id: string): Layout {
	const wanted = LAYOUTS.find((one) => one.id === id);
	if (wanted) return wanted;
	const opening = LAYOUTS.find((one) => one.id === 'side_by_side_by_side');
	return opening ?? LAYOUTS[0];
}

/** The shape as a `grid-template` value: rows over columns, every track an equal share. */
export function template(shape: Shape): string {
	/*
	 * Rows are the feed height and columns `minmax(0, auto)`, so a feed is the shape of its own
	 * picture and what is left over gathers at the outside of the wall. `1fr` only until the wall
	 * is measured (see `feedHeight`).
	 */
	return `repeat(${shape.rows}, var(--feed-height, 1fr)) / repeat(${shape.cols}, minmax(0, auto))`;
}

/** A `grid-template` for a picture of the shape: every place one square. */
export function pictureOf(shape: Shape, side: string): string {
	return `repeat(${shape.rows}, ${side}) / repeat(${shape.cols}, ${side})`;
}

/** One slot as a `grid-area` value. CSS counts tracks from one; this file counts from zero. */
export function area(slot: Slot): string {
	return `${slot.row + 1} / ${slot.col + 1} / span ${slot.rowSpan} / span ${slot.colSpan}`;
}

function copy(shape: Shape): Shape {
	return { rows: shape.rows, cols: shape.cols, slots: shape.slots.map((one) => ({ ...one })) };
}

/** Whether a slot covers this position. */
function covers(slot: Slot, row: number, col: number): boolean {
	return (
		row >= slot.row &&
		row < slot.row + slot.rowSpan &&
		col >= slot.col &&
		col < slot.col + slot.colSpan
	);
}

/** The ladder: the shapes a wall grows through, indexed by how many cells it has now. */
const LADDER: readonly LayoutId[] = ['single', 'side_by_side', 'side_by_side_by_side', 'grid'];

/**
 * The next shape up the ladder, or null at the top: the count alone decides, so a custom shape
 * straightens. A copy, since `duplicate` moves slots in what it is handed.
 */
export function grown(shape: Shape): Shape | null {
	const rung = LADDER[shape.slots.length];
	if (rung === undefined) return null;
	return copy(layout(rung).shape);
}

/**
 * Take one feed off the wall, keeping the last: the count decides as in `grown`, so a wall comes
 * down the rungs it went up.
 */
export function remove(shape: Shape, index: number): Shape {
	if (shape.slots.length <= 1 || shape.slots[index] === undefined) return shape;
	return copy(layout(LADDER[shape.slots.length - 2]).shape);
}

/** Whether Sift ships this shape. */
export function named(shape: Shape): LayoutId | null {
	const same = LAYOUTS.find((one) => same_shape(one.shape, shape));
	return same?.id ?? null;
}

function same_shape(left: Shape, right: Shape): boolean {
	if (left.rows !== right.rows || left.cols !== right.cols) return false;
	if (left.slots.length !== right.slots.length) return false;
	return left.slots.every((slot, index) => {
		const other = right.slots[index];
		return (
			slot.row === other.row &&
			slot.col === other.col &&
			slot.rowSpan === other.rowSpan &&
			slot.colSpan === other.colSpan
		);
	});
}

/** The shape as the server spells it (`row_span`), since the reader below takes either. */
export type StoredShape = components['schemas']['ShapeBody'];

export function writeShape(shape: Shape): StoredShape {
	return {
		rows: shape.rows,
		cols: shape.cols,
		slots: shape.slots.map((slot) => ({
			row: slot.row,
			col: slot.col,
			row_span: slot.rowSpan,
			col_span: slot.colSpan
		}))
	};
}

/** A stored shape, or null rather than a repair: the caller falls back to its saved layout. */
export function readShape(value: unknown): Shape | null {
	if (typeof value !== 'object' || value === null) return null;
	const held = value as Record<string, unknown>;
	const rows = held.rows;
	const cols = held.cols;
	const slots = held.slots;
	if (typeof rows !== 'number' || typeof cols !== 'number' || !Array.isArray(slots)) return null;
	if (rows < 1 || cols < 1 || slots.length < 1 || slots.length > MOST_CELLS) return null;
	const read: Slot[] = [];
	for (const entry of slots) {
		const made = readSlot(entry);
		if (made === null) return null;
		read.push(made);
	}
	const shape = { rows, cols, slots: read };
	for (const slot of shape.slots) {
		if (slot.rowSpan < 1 || slot.colSpan < 1) return null;
		if (slot.row < 0 || slot.col < 0) return null;
		if (slot.row + slot.rowSpan > rows || slot.col + slot.colSpan > cols) return null;
	}
	if (overlapping(shape)) return null;
	return shape;
}

function readSlot(entry: unknown): Slot | null {
	if (typeof entry !== 'object' || entry === null) return null;
	const slot = entry as Record<string, unknown>;
	const made = {
		row: slot.row,
		col: slot.col,
		rowSpan: slot.row_span ?? slot.rowSpan,
		colSpan: slot.col_span ?? slot.colSpan
	};
	if (Object.values(made).some((one) => typeof one !== 'number')) return null;
	return made as Slot;
}

// Two cells over one square is a wall that draws one on top of the other.
function overlapping(shape: Shape): boolean {
	for (let row = 0; row < shape.rows; row += 1) {
		for (let col = 0; col < shape.cols; col += 1) {
			if (shape.slots.filter((slot) => covers(slot, row, col)).length > 1) return true;
		}
	}
	return false;
}
