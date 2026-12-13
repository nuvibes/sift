/* A tile taken off the page is off the screen too, though no observer says so. */

import { afterEach, describe, expect, it } from 'vitest';
import { Grid } from '$lib/grid/grid.svelte';
import { WallMedia } from './wall-media.svelte';

let stop: (() => void) | null = null;

afterEach(() => {
	stop?.();
	stop = null;
});

function media(): WallMedia {
	let made: WallMedia | null = null;
	stop = $effect.root(() => {
		made = new WallMedia(
			new Grid(),
			(item) => item.id,
			() => {}
		);
	});
	return made as unknown as WallMedia;
}

describe('a tile leaving the wall', () => {
	it('is no longer counted on screen once its element is gone', async () => {
		const wall = media();
		const element = document.createElement('div');
		document.body.append(element);
		const unwatch = wall.observe(element, 'a');
		wall.onScreen.set('a', 1);

		element.remove();
		unwatch();
		await Promise.resolve();

		expect(wall.onScreen.has('a'), 'a tile taken off the page still holds its place').toBe(false);
	});

	it('keeps its place when it is only watched again where it stands', async () => {
		const wall = media();
		const element = document.createElement('div');
		document.body.append(element);
		const unwatch = wall.observe(element, 'a');
		wall.onScreen.set('a', 1);

		unwatch();
		wall.observe(element, 'a');
		await Promise.resolve();

		expect(wall.onScreen.has('a'), 'a tile moved to another row lost its preview').toBe(true);
		element.remove();
	});
});
