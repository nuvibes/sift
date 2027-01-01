import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { SideScroll } from './side-scroll.svelte';
import { NUDGE_FIRST_MS } from './scroll-nudge';

function strip({ items = 4, item = 100, wide = 250 } = {}): HTMLElement {
	const box = document.createElement('div');
	const list = document.createElement('ul');
	for (let at = 0; at < items; at += 1) {
		const one = document.createElement('li');
		Object.defineProperty(one, 'offsetWidth', { value: item, configurable: true });
		list.append(one);
	}
	box.append(list);
	Object.defineProperty(box, 'clientWidth', { value: wide, configurable: true });
	Object.defineProperty(box, 'scrollWidth', { value: items * item, configurable: true });
	box.scrollLeft = 0;
	document.body.append(box);
	return box;
}

let box: HTMLElement;

beforeEach(() => {
	vi.useFakeTimers();
	box = strip();
});

afterEach(() => {
	vi.useRealTimers();
	box.remove();
});

it('offers a way on and no way back at the start of a strip', () => {
	const side = new SideScroll();
	side.take(box);

	side.measure();

	expect(side.canBack).toBe(false);
	expect(side.canOn).toBe(true);
});

it('offers neither when the whole strip fits', () => {
	const narrow = strip({ items: 2, item: 100, wide: 400 });
	const side = new SideScroll();
	side.take(narrow);

	side.measure();

	expect(side.canBack).toBe(false);
	expect(side.canOn).toBe(false);
	narrow.remove();
});

it('takes half a pixel of slack at the far end', () => {
	const side = new SideScroll();
	side.take(box);
	box.scrollLeft = 400 - 250 - 0.4;

	side.measure();

	expect(side.canOn).toBe(false);
	expect(side.canBack).toBe(true);
});

it('moves by one ITEM, measured off the strip rather than named here', () => {
	const side = new SideScroll();
	side.take(box);

	side.nudge(1);

	expect(box.scrollLeft).toBe(100);
});

it('moves by the whole box when there is no item to measure', () => {
	const empty = document.createElement('div');
	Object.defineProperty(empty, 'clientWidth', { value: 250, configurable: true });
	Object.defineProperty(empty, 'scrollWidth', { value: 900, configurable: true });
	empty.scrollLeft = 0;
	const side = new SideScroll();
	side.take(empty);

	side.nudge(1);

	expect(empty.scrollLeft).toBe(250);
});

it('goes on moving while the arrow is held, and stops at the end on its own', () => {
	const long = strip({ items: 8, item: 100, wide: 250 });
	const side = new SideScroll();
	side.take(long);

	side.nudge(1);
	expect(long.scrollLeft).toBe(100);
	vi.advanceTimersByTime(NUDGE_FIRST_MS);
	expect(long.scrollLeft).toBe(200);

	vi.runOnlyPendingTimers();
	vi.runOnlyPendingTimers();
	vi.runOnlyPendingTimers();
	vi.runOnlyPendingTimers();
	expect(long.scrollLeft).toBe(600);
	vi.runOnlyPendingTimers();
	expect(long.scrollLeft).toBe(600);
	long.remove();
});

it('stops a hold when the pointer leaves', () => {
	const side = new SideScroll();
	side.take(box);

	side.nudge(1);
	side.stop();
	vi.runOnlyPendingTimers();

	expect(box.scrollLeft).toBe(100);
});

it('does nothing at all until a viewport has been handed over', () => {
	const side = new SideScroll();

	side.measure();
	side.nudge(1);
	side.stop();

	expect(side.canBack).toBe(false);
	expect(side.canOn).toBe(false);
	expect(side.watch()).toBeUndefined();
});

it('re-measures when the strip is scrolled, and lets go of it afterwards', () => {
	const side = new SideScroll();
	side.take(box);
	const stopWatching = side.watch();

	box.scrollLeft = 120;
	box.dispatchEvent(new Event('scroll'));
	expect(side.canBack).toBe(true);

	stopWatching?.();
	box.scrollLeft = 0;
	box.dispatchEvent(new Event('scroll'));
	expect(side.canBack).toBe(true);
});
