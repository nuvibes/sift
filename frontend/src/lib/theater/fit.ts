import type { Shape } from './layouts';

export type Aspect = number | null;

export const ASSUMED = 16 / 9;

export function wallAspect(shape: Shape, aspects: readonly Aspect[]): number | null {
	const rows = Math.max(1, shape.rows);
	const cols = Math.max(1, shape.cols);
	if (aspects.every((one) => one === null)) return null;
	const widest = new Array<number>(cols).fill(0);
	shape.slots.forEach((slot, at) => {
		const aspect = aspects[at] ?? ASSUMED;
		const across = Math.max(1, slot.colSpan);
		const down = Math.max(1, slot.rowSpan);
		const share = (down * aspect) / across;
		for (let step = 0; step < across; step += 1) {
			const column = slot.col + step;
			if (column < cols) widest[column] = Math.max(widest[column], share);
		}
	});
	const wide = widest.reduce((sum, one) => sum + one, 0);
	return wide > 0 ? wide / rows : null;
}

export const FEED_GAP_TOKEN = '--space-2';

export function feedGap(): number {
	const said = getComputedStyle(document.documentElement).getPropertyValue(FEED_GAP_TOKEN);
	return Number.parseFloat(said) || 0;
}

export function feedHeight(
	shape: Shape,
	box: { width: number; height: number },
	aspects: readonly Aspect[],
	gap: number
): number | null {
	if (box.width <= 0 || box.height <= 0) return null;

	const rows = Math.max(1, shape.rows);
	const cols = Math.max(1, shape.cols);
	const tall = (box.height - gap * (rows - 1)) / rows;
	if (tall <= 0) return null;

	const widest = new Array<number>(cols).fill(0);
	shape.slots.forEach((slot, at) => {
		const aspect = aspects[at] ?? ASSUMED;
		const across = Math.max(1, slot.colSpan);
		const down = Math.max(1, slot.rowSpan);
		const wide = tall * down * aspect + gap * (down - 1);
		const share = (wide - gap * (across - 1)) / across;
		for (let step = 0; step < across; step += 1) {
			const column = slot.col + step;
			if (column < cols) widest[column] = Math.max(widest[column], share);
		}
	});

	const pictures = widest.reduce((sum, one) => sum + one, 0);
	const gaps = gap * (cols - 1);
	if (pictures <= 0) return null;
	if (pictures + gaps <= box.width) return tall;

	const room = box.width - gaps;
	return room <= 0 ? null : tall * (room / pictures);
}
