/* A heart or stars set elsewhere, told to the wall that holds the row. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { assetState } from '$lib/library/changes.svelte';
import TileControls from './TileControls.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('is passed on for this file, and for no other', () => {
	const onchange = vi.fn();
	drawn = mount(TileControls, {
		target: document.body,
		props: { id: 'a1', favorite: false, rating: null, onchange }
	}) as Record<string, unknown>;
	flushSync();

	assetState.changed({ asset_id: 'a2', favorite: true, rating: 8 } as never);
	flushSync();
	expect(onchange).not.toHaveBeenCalled();

	assetState.changed({ asset_id: 'a1', favorite: true, rating: 8 } as never);
	flushSync();
	expect(onchange.mock.calls).toEqual([[{ favorite: true, rating: 8 }]]);
});
