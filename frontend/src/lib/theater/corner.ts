import { handPlace } from '$lib/components/player/motion';
import { stage } from '$lib/components/shell/stage.svelte';
import { mini } from '$lib/player/mini.svelte';
import { wallAspect } from './fit';
import { showing } from './wall.svelte';

export function toCorner(): void {
	if (mini.wall) {
		mini.close();
		return;
	}
	handPlace(document.querySelector('[data-theater-wall]')?.getBoundingClientRect() ?? null);
	if (stage.filling) stage.toggle();
	const wall = showing.wall;
	const shape =
		wall === null
			? null
			: wallAspect(
					wall.shape,
					wall.cells.map((one) => one.shape)
				);
	mini.openWall({ width: window.innerWidth, height: window.innerHeight }, shape);
}
