import type { Filled, JustifyOptions, LaidOutRow, Layable } from './justify';
import { layJoined, movedSeam } from './joined';

export interface WallReader {
	row(): number;
	readonly still: boolean;
	picking(): boolean;
	left(short: boolean): void;
	cameIn(files: number, by: number): void;
}

interface Drawn<T extends Layable> {
	items: readonly T[];
	rows: readonly LaidOutRow[];
	seam: number;
}

export function newcomers<T extends Layable>(held: readonly T[], answer: readonly T[]): T[] {
	const had = new Set(held.map((item) => item.id));
	const last = answer.findLastIndex((item) => had.has(item.id));
	return (last === -1 ? answer : answer.slice(0, last)).filter((item) => !had.has(item.id));
}

export function withoutNewcomers<T extends Layable>(
	held: readonly T[],
	answer: readonly T[]
): T[] | null {
	if (held.length === 0 || answer.length === 0) return null;
	const at = new Map(held.map((item, index) => [item.id, index]));
	const kept = answer.filter((item) => at.has(item.id));
	const places = kept.map((item) => at.get(item.id) ?? 0);
	const inOrder = places.every((place, index) => index === 0 || place > places[index - 1]);
	const asDrawn = kept.map((item, index) => shapedAs(held[places[index]], item));
	const reshaped = asDrawn.some((item, index) => item !== kept[index]);
	if (inOrder && !reshaped && newcomers(held, answer).length === 0) return null;
	const fresh = new Map(asDrawn.map((item) => [item.id, item]));
	const reached = places.at(-1) ?? -1;
	return held.flatMap((item, index) => fresh.get(item.id) ?? (index < reached ? [] : [item]));
}

function shapedAs<T extends Layable>({ width, height }: T, item: T): T {
	return item.width === width && item.height === height ? item : { ...item, width, height };
}

function firstOf<T extends Layable>(page: Drawn<T>, row: number): number {
	const id = page.rows[row]?.tiles[0]?.id;
	return id === undefined ? -1 : page.items.findIndex((item) => item.id === id);
}

export function seamFor<T extends Layable>(
	page: Drawn<T>,
	row: number,
	after: readonly T[]
): number {
	const looked = Math.max(page.seam, firstOf(page, Math.max(1, row)));
	const now = movedSeam(page.items, looked, after);
	if (now === 0 || now === after.length) return 0;
	const above = after.slice(0, now);
	const were = page.items.slice(0, looked);
	const asWas =
		above.length === were.length &&
		above.every((item, at) => item.id === were[at].id && shapedAs(were[at], item) === item);
	return asWas ? movedSeam(page.items, page.seam, after) % after.length : now;
}

export function lastKept<T extends Layable>(
	page: Drawn<T>,
	row: number,
	after: readonly T[]
): string | null {
	const id = page.rows[row]?.tiles.at(-1)?.id;
	const there = new Set(after.map((item) => item.id));
	const from = page.items.findIndex((item) => item.id === id);
	for (let at = from; at >= 0; at -= 1) if (there.has(page.items[at].id)) return page.items[at].id;
	return null;
}

interface PageShape extends JustifyOptions {
	seam: number;
	rows: number;
	until: string | null;
	last: boolean;
}

export function layPage(items: readonly Layable[], shape: PageShape): Filled {
	const from = (seam: number) => layJoined(items, { ...shape, seam, first: true }).rows;
	let laid = from(shape.seam);
	if (shape.seam > 0 && laid.length > 1 && !laid[0].filled) laid = from(0);
	const reaches = laid.findIndex((row) => row.tiles.some((tile) => tile.id === shape.until)) + 1;
	const wanted = Math.max(1, shape.rows, reaches);
	const rows = shape.last && laid.length === wanted + 1 ? laid : laid.slice(0, wanted);
	const used = rows.reduce((total, row) => total + row.tiles.length, 0);
	return { rows, used, full: rows.length >= shape.rows, skipped: 0 };
}

interface Standing {
	id: string;
	y: number;
}

export function movedBy(were: readonly Standing[], are: readonly Standing[]): number {
	const now = new Map(are.map((tile) => [tile.id, tile.y]));
	const held = were.find((tile) => now.has(tile.id));
	return held ? (now.get(held.id) ?? held.y) - held.y : 0;
}
