/* The preview beside the marks: where it stands once it loads, when it runs out, and a drag the
 * system takes away. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import ClipPanel from './ClipPanel.svelte';

let drawn: Record<string, unknown> | null = null;

/* Ten minutes on a track 1000 px wide: one pixel is 600 ms. */
beforeEach(() => {
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
	vi.spyOn(HTMLMediaElement.prototype, 'pause').mockReturnValue(undefined);
	drawn = mount(ClipPanel, {
		target: document.body,
		props: { src: '', durationMs: 600_000, startMs: 60_000, endMs: 240_000, kind: 'trim' }
	}) as Record<string, unknown>;
	flushSync();
	at('.timeline').getBoundingClientRect = () =>
		({ left: 0, top: 0, width: 1000, height: 44 }) as DOMRect;
	at('[data-end="start"]').setPointerCapture = () => {};
});
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const at = (selector: string) => document.querySelector<HTMLElement>(selector)!;
const said = (selector: string) => at(selector).getAttribute('aria-label');
const video = () => document.querySelector('video')!;
const play = () => document.querySelector<HTMLButtonElement>('.tools button')!;

it('opens on the first picture of the piece', () => {
	video().dispatchEvent(new Event('loadedmetadata'));
	flushSync();

	expect(video().currentTime).toBe(60);
	expect(said('.head')).toMatch(/1:00$/);
});

it('offers to play again once the video has run out', () => {
	play().click();
	flushSync();
	expect(words(play())).toBe('Stop');

	video().dispatchEvent(new Event('ended'));
	flushSync();
	expect(words(play())).toBe('Play selection');
});

it('leaves a mark where it was when the drag is taken away', () => {
	const point = (event: string, clientX: number) => {
		at('[data-end="start"]').dispatchEvent(new PointerEvent(event, { clientX, bubbles: true }));
		flushSync();
	};
	point('pointerdown', 100);
	point('pointermove', 150);
	expect(said('[data-end="start"]')).toMatch(/1:30$/);

	point('pointercancel', 150);
	point('pointermove', 300);

	expect(said('[data-end="start"]')).toMatch(/1:30$/);
});
