/* Taking back the first half of a double press, so the picture is as it was before it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { Zoomable } from './zoom.svelte';

let view: Zoomable;

beforeEach(() => {
	vi.useFakeTimers();
	view = new Zoomable();
	const picture = document.createElement('img');
	/* 400 by 300 at fit, its middle at 200, 150, growing as it is magnified. */
	picture.getBoundingClientRect = () =>
		new DOMRect(200 - 200 * view.zoom, 150 - 150 * view.zoom, 400 * view.zoom, 300 * view.zoom);
	view.watch(picture);
});

afterEach(() => vi.useRealTimers());

const pointer = (x: number, y: number) =>
	new PointerEvent('pointermove', { clientX: x, clientY: y, button: 0, cancelable: true });

describe('a press taken back', () => {
	it('puts a picture that was at fit back at fit, without gliding there', () => {
		view.step({ clientX: 300, clientY: 150 });
		expect(view.scale).toBe('2');
		expect(view.offset).toBe('-100px 0px');
		expect(view.transition).not.toBeNull();

		expect(view.undoStep()).toBe(true);
		expect(view.scale).toBeNull();
		expect(view.offset).toBeNull();
		expect(view.transition, 'the picture was seen shrinking back').toBeNull();
	});

	it('puts a magnified one back as far in and as far across as it was', () => {
		view.step({ clientX: 300, clientY: 200 });
		view.step({ clientX: 10, clientY: 10 });
		expect(view.magnified).toBe(false);

		expect(view.undoStep()).toBe(true);
		expect(view.scale).toBe('2');
		expect(view.offset).toBe('-100px -50px');
	});

	it('is taken back once', () => {
		view.step({ clientX: 200, clientY: 150 });
		view.undoStep();
		expect(view.undoStep()).toBe(false);
		expect(view.magnified).toBe(false);
	});

	it('is not there to take back before there has been one', () => {
		expect(view.undoStep()).toBe(false);
	});

	it.each<[string, () => void]>([
		['a wheel', () => void view.wheel(new WheelEvent('wheel', { deltaY: -200, cancelable: true }))],
		[
			'a drag',
			() => {
				view.grab(pointer(200, 150));
				view.drag(pointer(240, 150));
			}
		],
		['a new picture', () => view.reset()]
	])('is not taken back once %s has moved the picture since', (_, moves) => {
		view.step({ clientX: 200, clientY: 150 });
		moves();
		const [scale, offset] = [view.scale, view.offset];
		expect(view.undoStep()).toBe(false);
		expect([view.scale, view.offset]).toEqual([scale, offset]);
	});
});

it('forgets a drag at the next press, at fit too', () => {
	view.step({ clientX: 300, clientY: 150 });
	view.grab(pointer(200, 150));
	view.drag(pointer(260, 150));
	view.release(pointer(260, 150));
	expect(view.panned).toBe(true);

	view.wheel(new WheelEvent('wheel', { deltaY: 5000, cancelable: true }));
	expect(view.magnified).toBe(false);
	view.grab(pointer(200, 150));
	expect(view.panned).toBe(false);
});
