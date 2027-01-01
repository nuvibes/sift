export type TipSide = 'top' | 'bottom' | 'right' | 'left';

export type Box = Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>;

interface TipPlace {
	x: number;
	y: number;
	side: TipSide;
	arrow: number;
}

export interface Room {
	width: number;
	height: number;
	ceiling: number;
}

export const TIP_GAP = 8;
const TIP_EDGE = 4;
export const ARROW_INSET = 10;

const OPPOSITE: Record<TipSide, TipSide> = {
	top: 'bottom',
	bottom: 'top',
	right: 'left',
	left: 'right'
};

function fits(side: TipSide, t: Box, b: { width: number; height: number }, room: Room): boolean {
	if (side === 'top') return t.top - b.height - TIP_GAP >= room.ceiling + TIP_EDGE;
	if (side === 'bottom') return t.top + t.height + TIP_GAP + b.height <= room.height - TIP_EDGE;
	if (side === 'right') return t.left + t.width + TIP_GAP + b.width <= room.width - TIP_EDGE;
	return t.left - b.width - TIP_GAP >= TIP_EDGE;
}

function clamp(value: number, low: number, high: number): number {
	return Math.max(low, Math.min(value, Math.max(low, high)));
}

export function placeTip(
	t: Box,
	b: { width: number; height: number },
	wanted: TipSide,
	room: Room
): TipPlace {
	const flipped = OPPOSITE[wanted];
	const side = fits(wanted, t, b, room) || !fits(flipped, t, b, room) ? wanted : flipped;
	const top0 = room.ceiling + TIP_EDGE;
	const bottom0 = room.height - b.height - TIP_EDGE;
	const right0 = room.width - b.width - TIP_EDGE;
	if (side === 'top' || side === 'bottom') {
		const y = side === 'top' ? t.top - b.height - TIP_GAP : t.top + t.height + TIP_GAP;
		const x = clamp(t.left + (t.width - b.width) / 2, TIP_EDGE, right0);
		const arrow = clamp(t.left + t.width / 2 - x, ARROW_INSET, b.width - ARROW_INSET);
		return { x, y: clamp(y, top0, bottom0), side, arrow };
	}
	const x = side === 'right' ? t.left + t.width + TIP_GAP : t.left - b.width - TIP_GAP;
	const y = clamp(t.top + (t.height - b.height) / 2, top0, bottom0);
	const arrow = clamp(t.top + t.height / 2 - y, ARROW_INSET, b.height - ARROW_INSET);
	return { x: clamp(x, TIP_EDGE, right0), y, side, arrow };
}

export function windowRoom(): Room {
	const chrome =
		parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--window-chrome')) || 0;
	return { width: window.innerWidth, height: window.innerHeight, ceiling: chrome };
}
