export function thumbWidth(within: Element): number {
	const held = getComputedStyle(within).getPropertyValue('--slider-thumb');
	const found = Number.parseFloat(held);
	return Number.isFinite(found) ? found : 0;
}

// quirk: A custom property that holds var() is substituted where it is declared, not where it is used
export function alongTrack(fraction: number): string {
	const along = Math.min(Math.max(fraction, 0), 1);
	return `calc(var(--slider-thumb) / 2 + (100% - var(--slider-thumb)) * ${along})`;
}

export function fractionAt(across: number, width: number, thumb: number): number {
	const travel = width - thumb;
	if (travel <= 0) return 0;
	return Math.min(Math.max((across - thumb / 2) / travel, 0), 1);
}
