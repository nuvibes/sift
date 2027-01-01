export function rowsToFill(height: number): number {
	return Math.max(1, Math.ceil(window.innerHeight / Math.max(1, height)));
}

export function cardsToFill(width: number, shape: number): number {
	return Math.max(1, Math.ceil(window.innerWidth / width)) * rowsToFill(width * shape);
}
