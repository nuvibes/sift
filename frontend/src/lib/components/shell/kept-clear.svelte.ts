export const keptClear = $state<{ row: HTMLElement | null }>({ row: null });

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

export function keepClear(node: HTMLElement): () => void {
	keptClear.row = node;
	return () => {
		if (keptClear.row === node) keptClear.row = null;
	};
}
