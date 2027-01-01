import type { Narrowing } from '$lib/components/shell/screen-bar.svelte';
import { aims, aimsAtChosen } from './aim';
import type { Wall } from './wall.svelte';

export function editingCell(wall: Wall): number {
	return Math.min(wall.focused, wall.cells.length - 1);
}

export function narrowingFor(wall: Wall): Narrowing & { choose: (next: URLSearchParams) => void } {
	return {
		read: () => wall.cells[editingCell(wall)]?.narrowing ?? new URLSearchParams(),
		write: (next) =>
			wall.addressed.forEach((cell) => cell.narrowTo(next, { playing: !wall.paused })),
		choose: (next) => wall.addressed.forEach((cell) => cell.narrowTo(next, { playing: false })),
		pointing: aims(
			wall,
			aimsAtChosen(wall, () => editingCell(wall))
		),
		within: () => withinOf(wall.cells[editingCell(wall)]?.query ?? {})
	};
}

function withinOf({ screen_media }: Record<string, string>): URLSearchParams {
	return new URLSearchParams(screen_media ? { screen_media } : {});
}

export function narrowingName(wall: Wall): string {
	return wall.everyCell ? 'All cells' : `Cell ${editingCell(wall) + 1}`;
}
