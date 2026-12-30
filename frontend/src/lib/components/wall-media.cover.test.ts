/* Which tiles play: the one under the pointer, or everything in view when that was asked for. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import { Grid, type GridItem } from '$lib/grid/grid.svelte';
import { VIDEO_POOL_CAP, VISIBLE_POOL_CAP } from '$lib/grid/viewport.svelte';
import { WallMedia } from './wall-media.svelte';

const row = (id: string, preview = true) =>
	({ id, media_type: 'video', preview, concealed: false, art: 'v1' }) as GridItem;

let drawn: Record<string, unknown>;
let wall: WallMedia;
const fetched = vi.fn();

beforeEach(() => {
	fetched.mockResolvedValue({ ok: true, blob: async () => new Blob(['clip']) });
	vi.stubGlobal('fetch', fetched);
	URL.createObjectURL = vi.fn(() => 'blob:clip');
	URL.revokeObjectURL = vi.fn();
	const grid = new Grid();
	grid.items = [row('a'), row('b'), row('still', false)];
	/* Made during a component's setup, as a wall makes it: its effects belong to that component. */
	const holder = () => {
		wall = new WallMedia(grid, (item) => item.id);
		return {};
	};
	drawn = mount(holder, { target: document.body });
	flushSync();
});

afterEach(() => {
	unmount(drawn);
	gridAutoplay.mode = 'hover';
	vi.unstubAllGlobals();
	vi.resetAllMocks();
});

const asked = () => fetched.mock.calls.map(([address]) => String(address));

it('plays the tile under the pointer and stops when the pointer leaves', () => {
	wall.tileHovered('a', true);
	expect(wall.playing('a')).toBe(true);
	expect(wall.playing('b')).toBe(false);
	expect(asked()).toEqual([expect.stringContaining('/api/assets/a/preview')]);

	wall.tileHovered('a', false);
	expect(wall.playing('a')).toBe(false);
	expect(wall.pool.size).toBe(0);
});

it('asks for nothing and takes no slot under the pointer where no clip was built', () => {
	wall.tileHovered('still', true);
	expect(wall.playing('still')).toBe(false);
	expect(asked()).toEqual([]);
	expect(wall.pool.size).toBe(0);
});

it('keeps the newer hover when the older tile says the pointer left it late', () => {
	wall.tileHovered('a', true);
	wall.tileHovered('b', true);
	wall.tileHovered('a', false);
	expect(wall.playing('b')).toBe(true);
	expect(wall.playing('a')).toBe(false);
});

it('plays every clip in view once asked to, and none of the tiles without one', async () => {
	wall.onScreen.set('a', 1).set('b', 0.5).set('still', 1);
	expect(wall.pool.cap).toBe(VIDEO_POOL_CAP);

	gridAutoplay.mode = 'visible';
	flushSync();

	expect(wall.pool.cap).toBe(VISIBLE_POOL_CAP);
	expect(['a', 'b', 'still'].map((id) => wall.playing(id))).toEqual([true, true, false]);
	await vi.waitFor(() => expect(gridAutoplay.playing).toBe(2));

	gridAutoplay.mode = 'hover';
	flushSync();
	expect(wall.pool.size).toBe(0);
	expect(gridAutoplay.playing).toBe(0);
});

it('goes on playing a visible tile after the pointer has left it', () => {
	gridAutoplay.mode = 'visible';
	flushSync();
	wall.onScreen.set('a', 0.5);
	wall.tileHovered('a', true);
	wall.tileHovered('a', false);
	expect(wall.playing('a')).toBe(true);
});
