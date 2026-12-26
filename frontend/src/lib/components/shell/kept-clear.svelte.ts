/* The row a screen keeps clear of the bar's open panel: its title, where its own actions are. */
export const keptClear = $state<{ row: HTMLElement | null }>({ row: null });

/** Where the open panel hangs under this bar: how far down, clear of the title row, and the height
 *  left for it above the foot of the screen. */
export function panelPlace(
	bar: HTMLElement,
	title: HTMLElement | null
): { clear: number; room: number } {
	const foot = bar.getBoundingClientRect().bottom;
	const clear = title ? Math.max(0, Math.round(title.getBoundingClientRect().bottom - foot)) : 0;
	const screen = bar.closest('.screen-box')?.getBoundingClientRect().bottom ?? Infinity;
	const end = Math.min(window.innerHeight, screen);
	return { clear, room: Math.max(0, Math.floor(end - foot - clear)) };
}

/** Mark this element as the one the panel hangs below while it is on screen. */
export function keepClear(node: HTMLElement): () => void {
	keptClear.row = node;
	return () => {
		if (keptClear.row === node) keptClear.row = null;
	};
}
