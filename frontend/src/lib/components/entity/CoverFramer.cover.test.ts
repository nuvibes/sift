/* A cover framed over a picture the caller draws, and over one measured as it loads. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import type { Frame } from '$lib/entity/cover-frame';
import CoverFramer from './CoverFramer.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('draws the picture it is handed, at once, and opens on a portrait in its middle', () => {
	const onmeasured = vi.fn();
	const props = reactiveProps({
		frame: null as Frame | null,
		aspect: 1.5,
		src: '/reed.jpg',
		onmeasured,
		picture: createRawSnippet<[{ width: number; height: number }]>(() => ({
			render: () => '<i class="tile"></i>'
		}))
	});
	drawn = mount(CoverFramer, { target: document.body, props }) as Record<string, unknown>;
	flushSync();

	expect(document.querySelector('.stage .tile')).not.toBeNull();
	expect(document.querySelector('img')).toBeNull();
	expect(onmeasured.mock.calls).toEqual([[1.5]]);
	expect(props.frame).toMatchObject({ x: 0.25, y: 0, w: 0.5, h: 1 });
});

it('waits for a picture it has to measure', () => {
	drawn = mount(CoverFramer, { target: document.body, props: { src: '/reed.jpg' } }) as Record<
		string,
		unknown
	>;
	flushSync();
	expect(document.querySelector('.stage')).toBeNull();
	expect(document.body.textContent).toContain('Reading the picture.');

	const image = document.querySelector('img')!;
	Object.defineProperties(image, { naturalWidth: { value: 300 }, naturalHeight: { value: 200 } });
	image.dispatchEvent(new Event('load'));
	flushSync();

	expect(document.querySelector('.stage img')?.getAttribute('src')).toBe('/reed.jpg');
	expect(document.body.textContent).not.toContain('Reading the picture.');
});
