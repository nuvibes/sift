/* A video taken off the page has already let go of its source. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Tile from '$lib/components/Tile.svelte';
import { letGo, releaseVideo } from './let-go';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	vi.restoreAllMocks();
});

describe('a video element leaving the page', () => {
	it('is emptied and reloaded, which closes its stream', () => {
		const load = vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
		const element = document.createElement('video');
		element.setAttribute('src', '/api/assets/a/preview');

		letGo(element)();

		expect(element.hasAttribute('src')).toBe(false);
		expect(load).toHaveBeenCalledOnce();
	});

	it('lets go when a tile stops playing its preview', () => {
		vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
		const props = $state({
			item: { id: 'a', media_type: 'video', duration_ms: 4000 },
			width: 200,
			height: 120,
			thumbSrc: '/api/assets/a/thumb',
			previewSrc: '/api/assets/a/preview',
			playing: true
		});
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(Tile, { target: host, props });
		flushSync();
		const video = host.querySelector('video');
		expect(video?.getAttribute('src'), 'no preview was drawn, so nothing is tested').toBe(
			'/api/assets/a/preview'
		);

		props.playing = false;
		flushSync();

		expect(host.querySelector('video')).toBeNull();
		expect(video?.hasAttribute('src'), 'the preview left still holding its source').toBe(false);
	});

	it('is the same release a Theater cell gives its element', () => {
		const load = vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {});
		const element = document.createElement('video');
		element.src = '/x';
		releaseVideo(element);
		expect(element.getAttribute('src')).toBeNull();
		expect(load).toHaveBeenCalled();
	});
});
