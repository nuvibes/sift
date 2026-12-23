// SPDX-License-Identifier: AGPL-3.0-or-later
/* The scrolling region's arrows and its sideways wheel. jsdom lays nothing out, so each test says
   how large the box and its contents are, and reads where the box was scrolled to. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import Scroller from './Scroller.svelte';
import { nudgeDelay } from './scroll-nudge';

interface Sizes {
	scrollHeight?: number;
	clientHeight?: number;
	scrollWidth?: number;
	clientWidth?: number;
	offsetHeight?: number;
	offsetWidth?: number;
}

const ROW = 30;

let drawn: Record<string, unknown> | undefined;
let box: HTMLElement;
let watched: { run: (entries: { target: Element }[]) => void; on: Set<Element> }[] = [];

function draw(
	props: { arrows?: boolean; horizontal?: boolean; visibility?: 'always' },
	sizes: Sizes,
	inside = '<ul><li role="option" aria-selected="false">One</li></ul>'
): void {
	drawn = mount(Scroller, {
		target: document.body,
		props: {
			...props,
			children: createRawSnippet(() => ({ render: () => inside })),
			onviewport: (element: HTMLElement) => {
				box = element;
				resize(sizes);
				const row = element.querySelector('[role="option"]');
				if (row) Object.defineProperty(row, 'offsetHeight', { value: ROW });
			}
		}
	}) as Record<string, unknown>;
	flushSync();
	/* The box is measured as it is drawn, before this file could size it, so it is told again. */
	box.dispatchEvent(new Event('scroll'));
	flushSync();
}

/** Give the box its sizes, holding the scroll position within them as a browser does. */
function resize(sizes: Sizes): void {
	for (const [name, value] of Object.entries(sizes))
		Object.defineProperty(box, name, { configurable: true, value });
	let top = box.scrollTop;
	Object.defineProperty(box, 'scrollTop', {
		configurable: true,
		get: () => top,
		set: (next: number) => (top = Math.max(0, Math.min(next, box.scrollHeight - box.clientHeight)))
	});
}

/** Tell everything watching a size that it changed, as a browser does after laying out. */
function laidOut(): void {
	for (const one of watched) {
		const entries = [...one.on].map((target) => ({ target }));
		if (entries.length > 0) one.run(entries);
	}
	vi.advanceTimersByTime(20);
	flushSync();
}

/** The arrow at one end, or null while there is nothing further that way. */
function arrow(end: 'top' | 'bottom'): HTMLElement | null {
	return (
		[...document.querySelectorAll<HTMLElement>('.scroll-nudge')].find((one) => {
			const after = one.compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING;
			return end === 'top' ? after : !after;
		}) ?? null
	);
}

function point(end: 'top' | 'bottom', type: string): void {
	const at = arrow(end);
	if (!at) throw new Error(`no arrow at the ${end}`);
	at.dispatchEvent(new MouseEvent(type, { bubbles: true }));
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers();
	watched = [];
	vi.stubGlobal(
		'ResizeObserver',
		class {
			#on = new Set<Element>();
			constructor(run: (entries: { target: Element }[]) => void) {
				watched.push({ run, on: this.#on });
			}
			observe(target: Element) {
				this.#on.add(target);
			}
			unobserve(target: Element) {
				this.#on.delete(target);
			}
			disconnect() {
				this.#on.clear();
			}
		}
	);
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('the arrow at each end of a long list', () => {
	const LONG = { scrollHeight: 400, clientHeight: 300 };

	it('is drawn only where there is more that way', () => {
		draw({ arrows: true }, LONG);
		expect(arrow('top')).toBeNull();
		expect(arrow('bottom')).not.toBeNull();
		box.scrollTop = 50;
		box.dispatchEvent(new Event('scroll'));
		flushSync();
		expect(arrow('top')).not.toBeNull();
		expect(arrow('bottom')).not.toBeNull();
		box.scrollTop = 100;
		box.dispatchEvent(new Event('scroll'));
		flushSync();
		expect(arrow('bottom')).toBeNull();
	});

	it('is not drawn on a list that fits, nor where arrows were not asked for', () => {
		draw({ arrows: true }, { scrollHeight: 300, clientHeight: 300 });
		expect(document.querySelector('.scroll-nudge')).toBeNull();
		void unmount(drawn!, { outro: false });
		draw({}, LONG);
		expect(document.querySelector('.scroll-nudge')).toBeNull();
	});

	it('goes when the list gets shorter without being scrolled', () => {
		draw({ arrows: true }, LONG);
		resize({ scrollHeight: 300 });
		laidOut();
		expect(arrow('bottom')).toBeNull();
	});

	it('moves one row when pointed at, then on by a row a wait until the end', () => {
		draw({ arrows: true }, LONG);
		point('bottom', 'pointerenter');
		expect(box.scrollTop).toBe(ROW);
		vi.advanceTimersByTime(nudgeDelay(0) - 1);
		expect(box.scrollTop).toBe(ROW);
		vi.advanceTimersByTime(1);
		expect(box.scrollTop).toBe(2 * ROW);
		vi.advanceTimersByTime(5000);
		flushSync();
		expect(box.scrollTop).toBe(100);
		expect(arrow('bottom')).toBeNull();
		expect(vi.getTimerCount(), 'the arrow went on ringing at the end').toBe(0);
	});

	it('goes back up to the top the same way', () => {
		draw({ arrows: true }, LONG);
		box.scrollTop = 70;
		box.dispatchEvent(new Event('scroll'));
		flushSync();
		point('top', 'pointerdown');
		expect(box.scrollTop).toBe(70 - ROW);
		vi.advanceTimersByTime(5000);
		flushSync();
		expect(box.scrollTop).toBe(0);
		expect(arrow('top')).toBeNull();
	});

	for (const [starts, stops] of [
		['pointerenter', 'pointerleave'],
		['pointerdown', 'pointerup']
	]) {
		it(`stops on ${stops}, at either end`, () => {
			draw({ arrows: true }, { scrollHeight: 900, clientHeight: 300 });
			point('bottom', starts);
			point('bottom', stops);
			vi.advanceTimersByTime(5000);
			expect(box.scrollTop).toBe(ROW);
			box.scrollTop = 300;
			point('top', starts);
			point('top', stops);
			vi.advanceTimersByTime(5000);
			expect(box.scrollTop).toBe(300 - ROW);
		});
	}

	it('moves a line at a time where the list has no rows to measure', () => {
		draw({ arrows: true }, LONG, '<p>Words</p>');
		point('bottom', 'pointerenter');
		expect(box.scrollTop).toBe(24);
	});

	it('stops when the list closes under the pointer', async () => {
		draw({ arrows: true }, LONG);
		point('bottom', 'pointerenter');
		await unmount(drawn!, { outro: false });
		drawn = undefined;
		vi.advanceTimersByTime(5000);
		expect(box.scrollTop).toBe(ROW);
	});
});

describe('the bar', () => {
	const BOX = { offsetHeight: 100, offsetWidth: 100, clientHeight: 100, clientWidth: 100 };
	const thumbs = () =>
		['vertical', 'horizontal'].filter((way) =>
			document.querySelector(`.scroll-bar.${way} .scroll-thumb`)
		);

	it('has a handle each way there is more to see', () => {
		draw(
			{ horizontal: true, visibility: 'always' },
			{ ...BOX, scrollHeight: 400, scrollWidth: 400 }
		);
		laidOut();
		expect(thumbs()).toEqual(['vertical', 'horizontal']);
	});

	it('has none for contents that fit, and none sideways unless asked', () => {
		draw(
			{ horizontal: true, visibility: 'always' },
			{ ...BOX, scrollHeight: 100, scrollWidth: 100 }
		);
		laidOut();
		expect(thumbs()).toEqual([]);
		void unmount(drawn!, { outro: false });
		draw({ visibility: 'always' }, { ...BOX, scrollHeight: 400, scrollWidth: 400 });
		laidOut();
		expect(thumbs()).toEqual(['vertical']);
	});
});

describe('the wheel over a sideways strip', () => {
	const STRIP = { scrollWidth: 500, clientWidth: 200, scrollHeight: 40, clientHeight: 40 };

	/** Turn the wheel at a moment, and say whether the strip kept the turn from the page. */
	function turn(over: WheelEventInit, at = 1000): boolean {
		const event = new WheelEvent('wheel', { bubbles: true, cancelable: true, ...over });
		Object.defineProperty(event, 'timeStamp', { value: at });
		box.dispatchEvent(event);
		return event.defaultPrevented;
	}

	it('moves the strip sideways and keeps the page still', () => {
		draw({ horizontal: true }, STRIP);
		expect(turn({ deltaY: 60 })).toBe(true);
		expect(box.scrollLeft).toBe(60);
		expect(turn({ deltaY: -20 })).toBe(true);
		expect(box.scrollLeft).toBe(40);
	});

	it('reads a wheel that counts in lines, and one that counts in pages', () => {
		draw({ horizontal: true }, STRIP);
		turn({ deltaY: 2, deltaMode: 1 });
		expect(box.scrollLeft).toBe(48);
		turn({ deltaY: 1, deltaMode: 2 });
		expect(box.scrollLeft).toBe(248);
	});

	it('leaves a sideways turn, and an empty one, to the browser', () => {
		draw({ horizontal: true }, STRIP);
		expect(turn({ deltaX: 5, deltaY: 60 })).toBe(false);
		expect(turn({ deltaY: 0 })).toBe(false);
		expect(box.scrollLeft).toBe(0);
	});

	it('leaves the wheel alone on a region that also scrolls down', () => {
		draw({ horizontal: true }, { ...STRIP, scrollHeight: 400 });
		expect(turn({ deltaY: 60 })).toBe(false);
		expect(box.scrollLeft).toBe(0);
	});

	it('leaves the wheel alone where the region does not scroll sideways', () => {
		draw({}, STRIP);
		expect(turn({ deltaY: 60 })).toBe(false);
		expect(box.scrollLeft).toBe(0);
	});

	it('holds the page for the rest of a movement that reached the end, then lets it go', () => {
		draw({ horizontal: true }, STRIP);
		box.scrollLeft = 290;
		expect(turn({ deltaY: 60 }, 1000)).toBe(true);
		expect(box.scrollLeft).toBe(350);
		expect(turn({ deltaY: 60 }, 1250), 'the same movement reached the page').toBe(true);
		expect(turn({ deltaY: 60 }, 1501), 'a new movement was held back').toBe(false);
		expect(box.scrollLeft).toBe(350);
	});

	it('gives the page a turn back at the start of the strip', () => {
		draw({ horizontal: true }, STRIP);
		expect(turn({ deltaY: -60 })).toBe(false);
	});
});
