/* The rectangle moved whole by its middle, anywhere inside it and never off the picture. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import CropStage from './CropStage.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const START = { left: 100, top: 50, width: 200, height: 100 };
const props = reactiveProps({
	frame: { width: 1000, height: 500 },
	box: START,
	picture: createRawSnippet<[{ width: number; height: number }]>(() => ({
		render: () => '<img alt="" />'
	}))
});

/* Drawn at half its size, so a pixel of pointer is two of the picture. */
beforeEach(() => {
	props.box = START;
	drawn = mount(CropStage, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	at('.stage').getBoundingClientRect = () =>
		({ left: 0, top: 0, width: 500, height: 250 }) as DOMRect;
	at('.marquee').setPointerCapture = () => {};
});

const at = (selector: string) => document.querySelector<HTMLElement>(selector)!;
const point = (event: string, clientX: number, clientY: number) => {
	at('.marquee').dispatchEvent(new PointerEvent(event, { clientX, clientY, bubbles: true }));
	flushSync();
};

it('follows the pointer from where it was taken, keeping its size', () => {
	point('pointerdown', 80, 40);
	point('pointermove', 130, 60);

	expect(props.box).toEqual({ left: 200, top: 90, width: 200, height: 100 });
	expect(at('.marquee').style.left).toBe('20%');

	point('pointerup', 130, 60);
	point('pointermove', 300, 200);
	expect(props.box.left).toBe(200);
});

it('stops at the edge of the picture, and comes back with the pointer', () => {
	point('pointerdown', 80, 40);
	point('pointermove', -400, 900);
	expect(props.box).toEqual({ left: 0, top: 400, width: 200, height: 100 });

	point('pointermove', 80, 40);
	expect(props.box).toEqual(START);
});
