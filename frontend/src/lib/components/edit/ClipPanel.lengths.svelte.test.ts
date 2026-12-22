// SPDX-License-Identifier: AGPL-3.0-or-later
/* A clip chosen by its length, by its ends, by the keyboard, or as a GIF, and the preview that
 * plays only what is kept. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import ClipPanel from './ClipPanel.svelte';

const LONG = 600_000;
let shown: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
	vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => undefined);
});

afterEach(() => {
	if (shown) void unmount(shown);
	shown = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function draw(startMs: number, endMs: number, durationMs = LONG) {
	const props = reactiveProps({
		src: '',
		durationMs,
		startMs,
		endMs,
		kind: 'trim' as 'trim' | 'clip' | 'gif'
	});
	shown = mount(ClipPanel, { target: document.body, props });
	flushSync();
	const track = document.querySelector('.timeline') as HTMLElement;
	track.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 44 }) as DOMRect;
	for (const one of track.querySelectorAll<HTMLElement>('*')) one.setPointerCapture = () => {};
	return props;
}

const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label)!;
const press = (label: string) => {
	button(label).click();
	flushSync();
};
const video = () => document.querySelector('video')!;
const marks = (props: { startMs: number; endMs: number; kind: string }) => [
	props.startMs,
	props.endMs,
	props.kind
];

function drag(selector: string, from: number, to: number): void {
	const node = document.querySelector(selector)!;
	node.dispatchEvent(new PointerEvent('pointerdown', { clientX: from, bubbles: true }));
	node.dispatchEvent(new PointerEvent('pointermove', { clientX: to, bubbles: true }));
	node.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
	flushSync();
}

function key(end: 'start' | 'end', name: string, shiftKey = false): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key: name,
		shiftKey,
		bubbles: true,
		cancelable: true
	});
	document.querySelector(`[data-end="${end}"]`)!.dispatchEvent(event);
	flushSync();
	return event;
}

describe('a length', () => {
	it('is kept from where the piece starts, back from the end where it would run past it', () => {
		const props = draw(60_000, 240_000);
		press('15s');
		expect(marks(props)).toEqual([60_000, 75_000, 'clip']);
		props.startMs = 595_000;
		press('30s');
		expect(marks(props)).toEqual([570_000, 600_000, 'clip']);
	});

	it('is the whole of a shorter video', () => {
		const props = draw(2000, 4000, 8000);
		press('10s');
		expect(marks(props)).toEqual([0, 8000, 'clip']);
	});
});

describe('an end', () => {
	it('dragged turns a length back into a cut, and never crosses the other', () => {
		const props = draw(60_000, 240_000);
		press('60s');
		drag('[data-end="end"]', 200, 300);
		expect(marks(props)).toEqual([60_000, 180_000, 'trim']);
		drag('[data-end="start"]', 100, 900);
		expect(marks(props)).toEqual([179_500, 180_000, 'trim']);
	});

	it('moves a second by the arrows and ten with Shift, and by no other key', () => {
		const props = draw(60_000, 240_000);
		expect(key('start', 'ArrowRight').defaultPrevented).toBe(true);
		key('end', 'ArrowLeft', true);
		expect(key('end', 'Home').defaultPrevented).toBe(false);
		expect(marks(props)).toEqual([61_000, 230_000, 'trim']);
	});
});

describe('Create GIF', () => {
	it('stays on while the ends move, and off goes back to how the piece was chosen', () => {
		const props = draw(60_000, 240_000);
		press('5s');
		press('Create GIF');
		expect(props.kind).toBe('gif');
		press('Create GIF');
		expect(props.kind).toBe('clip');
		press('Create GIF');
		key('start', 'ArrowLeft');
		expect(props.kind).toBe('gif');
		press('Create GIF');
		expect(props.kind).toBe('trim');
	});
});

describe('the preview', () => {
	it('plays from the start of the piece and stops itself at its end', () => {
		draw(60_000, 70_000);
		press('Play selection');
		expect(video().currentTime).toBe(60);
		expect(button('Stop')).toBeDefined();

		video().currentTime = 65;
		video().dispatchEvent(new Event('timeupdate'));
		flushSync();
		expect(button('Stop')).toBeDefined();
		video().currentTime = 70.2;
		video().dispatchEvent(new Event('timeupdate'));
		flushSync();
		expect(button('Play selection')).toBeDefined();
		expect(video().currentTime).toBe(70);
	});

	it('stops on a second press, and when the browser will not play it', async () => {
		draw(60_000, 70_000);
		press('Play selection');
		press('Stop');
		expect(video().pause).toHaveBeenCalled();
		vi.mocked(HTMLMediaElement.prototype.play).mockRejectedValue(new Error('no'));
		press('Play selection');
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
		expect(button('Play selection')).toBeDefined();
	});

	it('is looked through with the head, which never leaves the piece', () => {
		draw(60_000, 240_000);
		drag('.head', 200, 250);
		expect(video().currentTime).toBe(150);
		drag('.head', 200, 950);
		expect(video().currentTime).toBe(240);
	});
});
