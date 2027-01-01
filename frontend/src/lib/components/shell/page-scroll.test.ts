import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { keptBy, pageScroll, scrollingBody } from './page-scroll';

function box(parent: ParentNode, { view = 800, content = 3000, top = 0 } = {}) {
	const element = document.createElement('div');
	parent.appendChild(element);
	let scrollTop = top;
	let scrollHeight = content;
	Object.defineProperty(element, 'scrollTop', {
		get: () => scrollTop,
		set: (value: number) => {
			scrollTop = value;
		},
		configurable: true
	});
	Object.defineProperty(element, 'clientHeight', { get: () => view, configurable: true });
	Object.defineProperty(element, 'scrollHeight', {
		get: () => scrollHeight,
		configurable: true
	});
	return {
		element,
		empty: () => {
			scrollHeight = view;
		},
		fill: () => {
			scrollHeight = content;
		},
		grow: (height: number) => {
			scrollHeight = height;
		}
	};
}

let frames: FrameRequestCallback[] = [];
let clock = 0;

function frame(ms = 16) {
	clock += ms;
	const due = frames;
	frames = [];
	for (const callback of due) callback(clock);
}

beforeEach(() => {
	frames = [];
	clock = 0;
	vi.spyOn(performance, 'now').mockImplementation(() => clock);
	vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
		frames.push(callback);
		return frames.length;
	});
	vi.stubGlobal('cancelAnimationFrame', (handle: number) => {
		frames[handle - 1] = () => {};
	});
});

afterEach(() => {
	pageScroll.restore(0);
	document.body.replaceChildren();
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
});

describe('what the router is told', () => {
	it('answers nought when no screen has said it has a scrolling box', () => {
		expect(pageScroll.capture()).toBe(0);
	});

	it('answers where the screen is scrolled to, in whole pixels', () => {
		const wall = box(document.body, { top: 406.4 });
		scrollingBody(wall.element);

		expect(pageScroll.capture()).toBe(406);
	});

	it('answers the INNERMOST box when a screen draws a frame inside a frame', () => {
		const outer = box(document.body, { top: 0 });
		const inner = box(outer.element, { top: 250 });
		scrollingBody(outer.element);
		scrollingBody(inner.element);

		expect(pageScroll.capture()).toBe(250);
	});

	it('does not answer with a box that is no longer on the page', () => {
		const gone = box(document.body, { top: 300 });
		scrollingBody(gone.element);
		gone.element.remove();

		expect(pageScroll.capture()).toBe(0);
	});

	it('forgets a box when its screen tears down', () => {
		const wall = box(document.body, { top: 300 });
		const forget = scrollingBody(wall.element);
		forget();

		expect(pageScroll.capture()).toBe(0);
	});
});

describe('putting a position back', () => {
	it('waits for the screen to have something in it, then puts it back', () => {
		const wall = box(document.body, { top: 0 });
		wall.empty();
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();
		expect(wall.element.scrollTop).toBe(0);

		wall.fill();
		frame();
		expect(wall.element.scrollTop).toBe(406);
	});

	it('holds it against a screen that sets its own box back to the top', () => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();
		expect(wall.element.scrollTop).toBe(406);

		wall.element.scrollTop = 0;
		frame();
		expect(wall.element.scrollTop).toBe(406);
	});

	it('keeps waiting while the screen is still filling, however slow the answer is', () => {
		const wall = box(document.body, { top: 0 });
		wall.empty();
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame(1000);
		wall.grow(1000);
		frame(1000);
		wall.grow(1100);
		frame(1000);

		wall.fill();
		frame();
		expect(wall.element.scrollTop).toBe(406);
	});

	it('gives up when a screen stops growing without ever being tall enough', () => {
		const wall = box(document.body, { top: 0 });
		wall.empty();
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame(100);
		frame(1600);

		wall.fill();
		frame();
		expect(wall.element.scrollTop).toBe(0);
		expect(frames).toHaveLength(0);
	});

	it('gives up rather than jumping a screen a second and a half later', () => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame(2000);
		wall.element.scrollTop = 0;
		frame();

		expect(wall.element.scrollTop).toBe(0);
		expect(frames).toHaveLength(0);
	});

	it('stops the moment somebody scrolls for themselves', () => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();
		window.dispatchEvent(new Event('wheel'));
		wall.element.scrollTop = 0;
		frame();

		expect(wall.element.scrollTop).toBe(0);
	});

	it.each(['keydown', 'pointerdown', 'touchstart'])('stops on a %s too', (gesture) => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();
		window.dispatchEvent(new Event(gesture));
		wall.element.scrollTop = 0;
		frame();

		expect(wall.element.scrollTop).toBe(0);
	});

	it('does nothing at all for a screen that was at the top', () => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(0);

		expect(frames).toHaveLength(0);
	});

	it.each([undefined, null, 'up a bit', Number.NaN, -20])(
		'refuses %s, which is what a snapshot from an older build looks like',
		(kept) => {
			const wall = box(document.body, { top: 0 });
			scrollingBody(wall.element);

			pageScroll.restore(kept);

			expect(frames).toHaveLength(0);
			expect(wall.element.scrollTop).toBe(0);
		}
	);

	it('reports the position it is still putting back, not the nought it is sitting at', () => {
		const wall = box(document.body, { top: 0 });
		wall.empty();
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();

		expect(pageScroll.capture()).toBe(406);
	});

	it('starts the new position rather than racing the old one', () => {
		const wall = box(document.body, { top: 0 });
		scrollingBody(wall.element);

		pageScroll.restore(406);
		frame();
		pageScroll.restore(120);
		frame();

		expect(wall.element.scrollTop).toBe(120);
		expect(frames).toHaveLength(1);
	});
});

describe('a wall that keeps its own place', () => {
	it('is asked for the place, and handed it back once what it stands on has landed', () => {
		const wall = box(document.body, { top: 900 });
		scrollingBody(wall.element);
		let landed = false;
		const place = vi.fn(() => landed);
		const forget = keptBy(wall.element, { capture: () => ({ at: 340, past: 12 }), place });
		const kept = pageScroll.capture();
		expect(kept).toEqual({ at: 340, past: 12 });

		pageScroll.restore(kept);
		for (let waited = 0; waited < 20; waited += 1) frame(1000);
		expect(place).toHaveBeenCalledWith({ at: 340, past: 12 });
		expect(frames.length, 'gave up while its page was still being read').toBeGreaterThan(0);
		expect(pageScroll.capture()).toEqual({ at: 340, past: 12 });

		landed = true;
		frame();
		const asked = place.mock.calls.length;
		frame();
		expect(place).toHaveBeenCalledTimes(asked);
		expect(wall.element.scrollTop).toBe(900);
		forget();
		expect(pageScroll.capture()).toBe(900);
	});

	it('answers in pixels while the wall keeps no place of its own', () => {
		const wall = box(document.body, { top: 250 });
		scrollingBody(wall.element);
		keptBy(wall.element, { capture: () => null, place: () => true });
		expect(pageScroll.capture()).toBe(250);
	});
});
