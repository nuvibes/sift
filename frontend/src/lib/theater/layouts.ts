import type { components } from '$lib/api/schema';

interface Slot {
	row: number;
	col: number;
	rowSpan: number;
	colSpan: number;
}

export type Shape = Omit<components['schemas']['ShapeBody'], 'slots'> & { slots: Slot[] };

export type Direction = 'left' | 'right' | 'up' | 'down';

export type LayoutId = 'single' | 'side_by_side' | 'stacked' | 'side_by_side_by_side' | 'grid';

export interface Layout {
	id: LayoutId;
	label: string;
	tooltip?: string;
	shape: Shape;
}

function at(row: number, col: number, rowSpan = 1, colSpan = 1): Slot {
	return { row, col, rowSpan, colSpan };
}

export const LAYOUTS: readonly Layout[] = [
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

export const MOST_CELLS = 4;

export const OPENING: Shape = { rows: 1, cols: 3, slots: [at(0, 0), at(0, 1), at(0, 2)] };

export function layout(id: string): Layout {
	const wanted = LAYOUTS.find((one) => one.id === id);
	if (wanted) return wanted;
	const opening = LAYOUTS.find((one) => one.id === 'side_by_side_by_side');
	return opening ?? LAYOUTS[0];
}

export function template(shape: Shape): string {
	return `repeat(${shape.rows}, var(--feed-height, 1fr)) / repeat(${shape.cols}, minmax(0, auto))`;
}

export function pictureOf(shape: Shape, side: string): string {
	return `repeat(${shape.rows}, ${side}) / repeat(${shape.cols}, ${side})`;
}

export function area(slot: Slot): string {
	return `${slot.row + 1} / ${slot.col + 1} / span ${slot.rowSpan} / span ${slot.colSpan}`;
}

function copy(shape: Shape): Shape {
	return { rows: shape.rows, cols: shape.cols, slots: shape.slots.map((one) => ({ ...one })) };
}

function covers(slot: Slot, row: number, col: number): boolean {
	return (
		row >= slot.row &&
		row < slot.row + slot.rowSpan &&
		col >= slot.col &&
		col < slot.col + slot.colSpan
	);
}

const LADDER: readonly LayoutId[] = ['single', 'side_by_side', 'side_by_side_by_side', 'grid'];

export function grown(shape: Shape): Shape | null {
	const rung = LADDER[shape.slots.length];
	if (rung === undefined) return null;
	return copy(layout(rung).shape);
}

export function remove(shape: Shape, index: number): Shape {
	if (shape.slots.length <= 1 || shape.slots[index] === undefined) return shape;
	return copy(layout(LADDER[shape.slots.length - 2]).shape);
}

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

function overlapping(shape: Shape): boolean {
	for (let row = 0; row < shape.rows; row += 1) {
		for (let col = 0; col < shape.cols; col += 1) {
			if (shape.slots.filter((slot) => covers(slot, row, col)).length > 1) return true;
		}
	}
	return false;
}
