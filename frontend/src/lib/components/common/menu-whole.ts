export const WHOLE_MENU = { class: 'ui-menu whole', collisionPadding: 8 } as const;

export const CHOOSER_MENU = { class: 'ui-menu' } as const;

interface ChooserRoom {
	top: number;
	bottom: number;
	window: number;
	chrome: number;
	ceiling: number;
}

export function chooserSide(room: ChooserRoom): 'top' | 'bottom' {
	const below = room.window - room.bottom;
	const above = room.top - room.chrome;
	if (below >= room.ceiling) return 'bottom';
	return above > below ? 'top' : 'bottom';
}

export function rootLength(name: string, fallback: number): number {
	const said = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
	const value = said.endsWith('px') ? parseFloat(said) : NaN;
	return Number.isFinite(value) ? value : fallback;
}

const SHEET_FLOOR_ROWS = 2;

export function sheetCeiling(room: { bottom: number; window: number; row: number }): number {
	const floor = room.row * (SHEET_FLOOR_ROWS + 1);
	return Math.max(Math.floor(room.window - room.bottom), floor);
}
