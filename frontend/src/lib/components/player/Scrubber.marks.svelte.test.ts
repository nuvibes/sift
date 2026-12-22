// SPDX-License-Identifier: AGPL-3.0-or-later
/* The pointer on the timeline: the frame it would seek to, and the two ends of a loop dragged or
 * nudged. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Scrubber from './Scrubber.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

const SHEET = {
	columns: 5,
	rows: 5,
	tile_width: 160,
	tile_height: 90,
	interval_ms: 2000,
	count: 25
};

function draw(props: object = {}, width = 1000) {
	const onmark = vi.fn();
	const onseek = vi.fn();
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Scrubber, {
		target: host,
		props: {
			position: 30,
			duration: 100,
			onseek,
			onmark,
			pointA: 20,
			pointB: 60,
			...props
		} as never
	});
	flushSync();
	const box = host.querySelector<HTMLElement>('.timeline')!;
	box.getBoundingClientRect = () => ({ left: 100, top: 0, width, height: 20 }) as DOMRect;
	for (const one of host.querySelectorAll<HTMLElement>('.marker')) {
		one.setPointerCapture = vi.fn();
		one.releasePointerCapture = vi.fn();
	}
	return { onmark, onseek, box };
}

const marker = (label: RegExp) =>
	[...host.querySelectorAll<HTMLElement>('.marker')].find((one) =>
		label.test(one.getAttribute('aria-label') ?? '')
	)!;

function point(on: Element, kind: string, clientX = 0): PointerEvent {
	const event = new PointerEvent(kind, { clientX, bubbles: true, cancelable: true });
	on.dispatchEvent(event);
	flushSync();
	return event;
}

function key(on: Element, name: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
	on.dispatchEvent(event);
	flushSync();
	return event;
}

describe("a loop's end", () => {
	it('follows the pointer once it is held, and never past the track', () => {
		const { onmark } = draw();
		const start = marker(/^Loop start/);
		point(start, 'pointermove', 500);
		expect(onmark).not.toHaveBeenCalled();

		point(start, 'pointerdown', 300);
		point(start, 'pointermove', 500);
		expect(onmark).toHaveBeenLastCalledWith('a', 40);
		point(start, 'pointermove', 5000);
		expect(onmark).toHaveBeenLastCalledWith('a', 100);
		point(start, 'pointermove', 0);
		expect(onmark).toHaveBeenLastCalledWith('a', 0);

		point(start, 'pointerup', 0);
		onmark.mockClear();
		point(start, 'pointermove', 500);
		expect(onmark).not.toHaveBeenCalled();
	});

	it('moves a second by the arrows, stopping at either end of the file', () => {
		const { onmark } = draw({ pointA: 0.4, pointB: 99.5 });
		key(marker(/^Loop start/), 'ArrowLeft');
		expect(onmark).toHaveBeenLastCalledWith('a', 0);
		expect(key(marker(/^Loop end/), 'ArrowRight').defaultPrevented).toBe(true);
		expect(onmark).toHaveBeenLastCalledWith('b', 100);
		onmark.mockClear();
		key(marker(/^Loop end/), 'Home');
		expect(onmark).not.toHaveBeenCalled();
	});

	it('stays put where the marks cannot be moved, or nothing is laid out yet', () => {
		draw({ onmark: undefined });
		const start = marker(/^Loop start/);
		expect(point(start, 'pointerdown', 300).defaultPrevented).toBe(false);
		void unmount(drawn!);
		document.body.innerHTML = '';

		const { onmark } = draw({}, 0);
		point(marker(/^Loop end/), 'pointerdown', 300);
		point(marker(/^Loop end/), 'pointermove', 500);
		expect(onmark).not.toHaveBeenCalled();
	});
});

describe('the frame above the pointer', () => {
	const shown = () => host.querySelector('.timeline')!.textContent ?? '';

	it('is drawn while the pointer is on it, further along as the pointer is', () => {
		const { box } = draw({ sheet: SHEET, sheetUrl: '/sheet', pointA: null, pointB: null });
		const before = shown();
		point(box, 'pointermove', 100);
		const strip = host.querySelector('img')!;
		Object.defineProperty(strip, 'naturalWidth', { value: 800 });
		Object.defineProperty(strip, 'naturalHeight', { value: 450 });
		strip.dispatchEvent(new Event('load'));
		flushSync();
		expect(shown()).toContain('0:00');
		point(box, 'pointermove', 1100);
		expect(shown()).toContain('1:40');
		point(box, 'pointerleave');
		expect(shown()).toBe(before);
	});

	it('is not drawn for a file with none', () => {
		const { box } = draw({ pointA: null, pointB: null });
		const before = host.innerHTML;
		point(box, 'pointermove', 600);
		expect(host.innerHTML).toBe(before);
	});
});
