/* How many placeholders cover the window, whatever is drawn above them: `Loading` cuts the rest. */

/** Rows of this height, gap and all, that cover the window. */
export function rowsToFill(height: number): number {
	return Math.max(1, Math.ceil(window.innerHeight / Math.max(1, height)));
}

/** Cards of this width and shape (height over width) that cover the window. */
export function cardsToFill(width: number, shape: number): number {
	return Math.max(1, Math.ceil(window.innerWidth / width)) * rowsToFill(width * shape);
}
