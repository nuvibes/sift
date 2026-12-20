/*
 * Where a floating tip sits beside its control, and where its arrow meets the bubble's edge.
 *
 * Shared by the Label, the Hint and the Guide step so all three flip and point the same way. Pure,
 * so the flip and the arrow's shift are tested without a layout engine.
 */

export type TipSide = 'top' | 'bottom' | 'right' | 'left';

export type Box = Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>;

interface TipPlace {
	x: number;
	y: number;
	/** The side the bubble ended on, after any flip; the arrow is on the opposite edge. */
	side: TipSide;
	/** The arrow's centre along that edge, in px from the bubble's left (or top, for a side tip). */
	arrow: number;
}

export interface Room {
	width: number;
	height: number;
	/** The usable top: the foot of the window's title strip. */
	ceiling: number;
}

/** Matches --space-2: the resting offset from the control. */
export const TIP_GAP = 8;
/** How far the bubble keeps off the viewport's edge. */
const TIP_EDGE = 4;
/** How near the arrow may come to a corner: past it the arrow would leave the rounded edge. */
export const ARROW_INSET = 10;

const OPPOSITE: Record<TipSide, TipSide> = {
	top: 'bottom',
	bottom: 'top',
	right: 'left',
	left: 'right'
};

/** Whether the bubble fits on `side` without crossing the viewport's edge. */
function fits(side: TipSide, t: Box, b: { width: number; height: number }, room: Room): boolean {
	if (side === 'top') return t.top - b.height - TIP_GAP >= room.ceiling + TIP_EDGE;
	if (side === 'bottom') return t.top + t.height + TIP_GAP + b.height <= room.height - TIP_EDGE;
	if (side === 'right') return t.left + t.width + TIP_GAP + b.width <= room.width - TIP_EDGE;
	return t.left - b.width - TIP_GAP >= TIP_EDGE;
}

function clamp(value: number, low: number, high: number): number {
	return Math.max(low, Math.min(value, Math.max(low, high)));
}

/**
 * The bubble's corner, the side it ended on and where its arrow sits. A side with no room flips to
 * its opposite before anything is clamped, so the bubble never covers the control it points at.
 */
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

/** The room the current window leaves, below the title strip. */
export function windowRoom(): Room {
	const chrome =
		parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--window-chrome')) || 0;
	return { width: window.innerWidth, height: window.innerHeight, ceiling: chrome };
}
