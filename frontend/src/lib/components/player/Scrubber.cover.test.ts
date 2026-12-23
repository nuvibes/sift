/* The curve of what is replayed: there while somebody is at the timeline, by pointer or keyboard. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Scrubber from './Scrubber.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

beforeEach(() => {
	drawn = mount(Scrubber, {
		target: document.body,
		props: { position: 30, duration: 120, onseek: () => {}, replays: [0.1, 0.9, 0.4] }
	}) as Record<string, unknown>;
	flushSync();
});

const shown = () => document.querySelector('.curve')!.getAttribute('aria-hidden') !== 'true';

it('shows while the pointer is on the timeline', () => {
	const timeline = document.querySelector('.timeline')!;
	expect(shown()).toBe(false);

	timeline.dispatchEvent(new PointerEvent('pointerenter'));
	flushSync();
	expect(shown()).toBe(true);

	timeline.dispatchEvent(new PointerEvent('pointerleave'));
	flushSync();
	expect(shown()).toBe(false);
});

it('shows while the keyboard is in the timeline', () => {
	const slider = document.querySelector<HTMLInputElement>('input[type="range"]')!;

	slider.focus();
	flushSync();
	expect(shown()).toBe(true);

	slider.blur();
	flushSync();
	expect(shown()).toBe(false);
});
