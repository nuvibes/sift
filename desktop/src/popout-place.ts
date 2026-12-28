/* Where the player's own window opens: where it was last left on the display Sift is on, or the
 * lower right of that display, always wholly on a display that is there now. */

import type { Rectangle } from 'electron';

/** One display's last place for the window, as the shell's settings keep it. */
export interface SavedPlace {
	display: number;
	x: number;
	y: number;
	width: number;
	height: number;
}

/** A display as the window needs it: its id and the area windows may use. */
export interface Area {
	id: number;
	workArea: Rectangle;
}

export const MIN_WIDTH = 320;
export const MIN_HEIGHT = 180;
const FIRST_WIDTH = 480;
const MARGIN = 16;
const WIDE = 16 / 9;
/** Enough for every display a desk has had; the oldest goes first. */
const KEPT = 8;

/* Checked, not cast: the settings file is hand-editable. */
export function isPlace(v: unknown): v is SavedPlace {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return ['display', 'x', 'y', 'width', 'height'].every((key) => Number.isFinite(o[key]));
}

/** The window's bounds: the place kept for `on`, pulled wholly onto it, or its lower right. */
export function placeFor(saved: readonly SavedPlace[], on: Area, shape: number | null): Rectangle {
	const kept = saved.find((one) => one.display === on.id);
	return kept === undefined ? lowerRight(on.workArea, shape) : pulledOnto(kept, on.workArea);
}

/** A place moved and shrunk until all of it is inside the area, keeping its size where it fits. */
export function pulledOnto(place: Rectangle, area: Rectangle): Rectangle {
	const width = Math.min(Math.max(place.width, MIN_WIDTH), area.width);
	const height = Math.min(Math.max(place.height, MIN_HEIGHT), area.height);
	return {
		width,
		height,
		x: Math.min(Math.max(place.x, area.x), area.x + area.width - width),
		y: Math.min(Math.max(place.y, area.y), area.y + area.height - height)
	};
}

function lowerRight(area: Rectangle, shape: number | null): Rectangle {
	const width = Math.max(Math.min(FIRST_WIDTH, Math.round(area.width / 3)), MIN_WIDTH);
	const height = Math.max(Math.round(width / (shape ?? WIDE)), MIN_HEIGHT);
	return pulledOnto(
		{
			width,
			height,
			x: area.x + area.width - width - MARGIN,
			y: area.y + area.height - height - MARGIN
		},
		area
	);
}

/** The place asked for, changed by as much as the window was moved and sized since it was drawn. A
 * scaled display draws a place a few pixels off, which kept as it is would add up at each opening. */
export function movedAsMuch(asked: Rectangle, drawn: Rectangle, left: Rectangle): Rectangle {
	return {
		x: asked.x + left.x - drawn.x,
		y: asked.y + left.y - drawn.y,
		width: asked.width + left.width - drawn.width,
		height: asked.height + left.height - drawn.height
	};
}

/** The places with this display's replaced by where the window was just left. */
export function remembered(
	saved: readonly SavedPlace[],
	display: number,
	bounds: Rectangle
): SavedPlace[] {
	const others = saved.filter((one) => one.display !== display);
	return [{ display, ...bounds }, ...others].slice(0, KEPT);
}
