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

describe('fingers on a phone', () => {
	/* A 400 by 800 frame, the picture twice as wide as tall: 400 by 200 at fit, its middle 200, 400. */
	let picture: HTMLElement;

	function draw(element: HTMLElement, own: { width: number; height: number } | null) {
		const frame = document.createElement('div');
		frame.getBoundingClientRect = () => new DOMRect(0, 0, 400, 800);
		frame.append(element);
		if (element instanceof HTMLImageElement && own) {
			Object.defineProperty(element, 'naturalWidth', { value: own.width });
			Object.defineProperty(element, 'naturalHeight', { value: own.height });
		} else if (element instanceof HTMLCanvasElement && own) Object.assign(element, own);
		picture = element;
		view.watch(element);
	}

	beforeEach(() => draw(document.createElement('img'), { width: 2000, height: 1000 }));

	const finger = (pointerId: number, clientX: number, clientY: number) =>
		new PointerEvent('pointermove', { pointerId, clientX, clientY, pointerType: 'touch' });

	function pinch(from: [number, number], to: [number, number], y = 400) {
		view.touch(finger(1, from[0], y));
		view.touch(finger(2, from[1], y));
		view.touchMove(finger(1, to[0], y));
		view.touchMove(finger(2, to[1], y));
	}

	it('scales the picture as the two part, about the point between them', () => {
		pinch([250, 350], [200, 400]);
		expect(view.zoom).toBe(2);
		/* 100 right of the middle at fit is 200 right of it at twice the size, so it moves 100 back. */
		expect(view.offset).toBe('-100px 0px');
	});

	it('goes no further in than the most, nor out past fit', () => {
		pinch([190, 210], [0, 400]);
		expect(view.zoom).toBe(8);
		pinch([0, 400], [199, 201]);
		expect(view.zoom).toBe(1);
		expect(view.offset).toBeNull();
	});

	it('never moves the picture off its own edges, nor at all the way it still fits', () => {
		view.doubleTap({ clientX: 200, clientY: 400 });
		view.touch(finger(1, 200, 400));
		view.touchMove(finger(1, 900, 700));
		/* 1000 by 500 in 400 by 800: 300 to spare across, none down. */
		expect(view.offset).toBe('300px 0px');
	});

	it('moves with one finger only while magnified', () => {
		view.touch(finger(1, 200, 400));
		view.touchMove(finger(1, 260, 400));
		expect(view.offset).toBeNull();
	});

	it('is held anew by the finger left, without a jump', () => {
		pinch([150, 250], [100, 300]);
		view.touchEnd(finger(2, 300, 400));
		view.touchMove(finger(1, 90, 400));
		expect(view.zoom).toBe(2);
		expect(view.offset).toBe('-10px 0px');
	});

	it('goes the rest of the way when let go of at nearly fit', () => {
		pinch([100, 300], [95, 305]);
		expect(view.magnified).toBe(true);
		view.touchEnd(finger(1, 95, 400));
		expect(view.magnified).toBe(true);
		view.touchEnd(finger(2, 305, 400));
		expect(view.magnified).toBe(false);
		expect(view.transition).not.toBeNull();
	});

	it('goes in about the point double tapped, and back to fit on the next', () => {
		view.doubleTap({ clientX: 240, clientY: 400 });
		expect(view.zoom).toBe(2.5);
		expect(view.offset).toBe('-60px 0px');
		expect(view.transition).not.toBeNull();
		view.doubleTap({ clientX: 10, clientY: 10 });
		expect(view.magnified).toBe(false);
	});

	it('knows a canvas by its own size, and takes a picture not read yet for the whole frame', () => {
		draw(document.createElement('canvas'), { width: 200, height: 100 });
		view.doubleTap({ clientX: 200, clientY: 100 });
		expect(view.offset).toBe('0px 0px');
		view.reset();
		draw(document.createElement('img'), null);
		view.doubleTap({ clientX: 200, clientY: 100 });
		expect(view.offset).toBe('0px 450px');
	});

	it('does nothing to a picture with no room, or for a finger that never landed', () => {
		picture.parentElement!.getBoundingClientRect = () => new DOMRect();
		view.doubleTap({ clientX: 200, clientY: 400 });
		pinch([150, 250], [100, 300]);
		expect(view.magnified).toBe(false);
		view.touchMove(finger(9, 0, 0));
		view.touchEnd(finger(9, 0, 0));
		expect(view.magnified).toBe(false);
	});

	it('lets go of everything when the picture changes', () => {
		pinch([150, 250], [100, 300]);
		view.reset();
		view.touchMove(finger(1, 0, 400));
		expect(view.magnified).toBe(false);
	});
});
