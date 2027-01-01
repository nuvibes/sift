import { beforeEach, describe, expect, it } from 'vitest';

import {
	fit,
	handover,
	MIN_HEIGHT,
	MIN_WIDTH,
	mini,
	resized,
	restingPlace,
	shapedTo
} from './mini.svelte';

const WINDOW = { width: 1280, height: 800 };

beforeEach(() => {
	localStorage.clear();
	mini.close();
});

describe('where it sits', () => {
	it('rests out of the way in the corner when it has never been moved', () => {
		const place = restingPlace(WINDOW);

		expect(place.x + place.width).toBe(WINDOW.width - 16);
		expect(place.y + place.height).toBe(WINDOW.height - 16);
	});

	it('opens at the size that was asked for on a window with room for it', () => {
		const place = restingPlace({ width: 2560, height: 1400 });

		expect(place.width).toBe(520);
		expect(place.x + place.width).toBe(2560 - 16);
		expect(place.y + place.height).toBe(1400 - 16);
	});

	it('takes a share of a window too narrow for that, rather than a third of the screen', () => {
		const place = restingPlace(WINDOW);

		expect(place.width).toBe(Math.round(WINDOW.width * 0.26));
		expect(place.width).toBeLessThan(520);
	});

	it('takes its height from the shape of what is playing, and still lands in the corner', () => {
		const place = restingPlace({ width: 2560, height: 1400 }, 9 / 16);

		expect(place.height).toBeGreaterThan(place.width);
		expect(place.x + place.width).toBe(2560 - 16);
		expect(place.y + place.height).toBe(1400 - 16);
	});

	it('is brought back inside a window it no longer fits', () => {
		const place = fit({ x: 1200, y: 700, width: 384, height: 216 }, { width: 800, height: 600 });

		expect(place.x + place.width).toBeLessThanOrEqual(800);
		expect(place.y + place.height).toBeLessThanOrEqual(600);
	});

	it('never goes off the top or the left either', () => {
		const place = fit({ x: -400, y: -80, width: 384, height: 216 }, WINDOW);

		expect(place.x).toBe(0);
		expect(place.y).toBe(0);
	});

	it('never goes above the room it is given, which is not always the top of the window', () => {
		const place = fit({ x: 100, y: -80, width: 384, height: 216 }, { ...WINDOW, top: 36 });

		expect(place.y).toBe(36);
	});

	it('keeps a panel below the strip even when there is no room for it', () => {
		const place = fit(
			{ x: 0, y: 0, width: 384, height: 216 },
			{ width: 800, height: 200, top: 36 }
		);

		expect(place.y).toBe(36);
	});

	it('stops shrinking before it stops being a picture', () => {
		const place = fit({ x: 0, y: 0, width: 40, height: 20 }, WINDOW);

		expect(place.width).toBe(MIN_WIDTH);
		expect(place.height).toBe(MIN_HEIGHT);
	});

	it('is not made bigger than the window it is in', () => {
		const place = fit({ x: 0, y: 0, width: 5000, height: 5000 }, { width: 600, height: 400 });

		expect(place.width).toBe(600);
		expect(place.height).toBe(400);
	});

	it('still fits a window smaller than the smallest panel', () => {
		const place = fit({ x: 0, y: 0, width: 384, height: 216 }, { width: 120, height: 90 });

		expect(place.width).toBe(MIN_WIDTH);
		expect(place.height).toBe(MIN_HEIGHT);
		expect(place.x).toBe(0);
	});
});

describe('what it remembers', () => {
	it('opens where it was last left', () => {
		mini.settle({ x: 40, y: 60, width: 500, height: 280 }, WINDOW);
		mini.close();

		mini.open({ id: 'asset-1' }, WINDOW);

		expect(mini.place).toEqual({ x: 40, y: 60, width: 500, height: 280 });
		expect(mini.showing).toBe(true);
	});

	it('forgets what was playing, and only that', () => {
		mini.open({ id: 'asset-1' }, WINDOW);
		const place = mini.place;
		mini.close();

		expect(mini.showing).toBe(false);
		expect(mini.asset).toBeNull();
		mini.open({ id: 'asset-2' }, WINDOW);
		expect(mini.place).toEqual(place);
	});

	it('does not write down a place the window forced on it', () => {
		mini.settle({ x: 800, y: 500, width: 384, height: 216 }, WINDOW);
		mini.open({ id: 'asset-1' }, WINDOW);

		mini.reflow({ width: 700, height: 500 });
		expect(mini.place.x).toBeLessThan(800);

		mini.close();
		mini.open({ id: 'asset-1' }, WINDOW);
		expect(mini.place.x).toBe(800);
	});

	it('opens in the corner when what was stored is not a place', () => {
		localStorage.setItem('sift.mini.place', '{"x":"over there"}');

		mini.open({ id: 'asset-1' }, WINDOW);

		expect(mini.place).toEqual(restingPlace(WINDOW));
	});
});

describe('resizing by an edge rather than a corner', () => {
	const from = { x: 100, y: 100, width: 400, height: 300 };

	it('moves the far edge and leaves the near one where it is', () => {
		expect(resized(from, 'se', 60, 40)).toEqual({ x: 100, y: 100, width: 460, height: 340 });
	});

	it('moves the panel when the edge being dragged is the top or the left', () => {
		expect(resized(from, 'nw', -50, -30)).toEqual({ x: 50, y: 70, width: 450, height: 330 });
	});

	it('changes one dimension when an edge is dragged, not both', () => {
		expect(resized(from, 's', 80, 40), 'the width moved while the bottom edge was dragged').toEqual(
			{ x: 100, y: 100, width: 400, height: 340 }
		);
		expect(resized(from, 'e', 80, 40), 'the height moved while a side was dragged').toEqual({
			x: 100,
			y: 100,
			width: 480,
			height: 300
		});
	});

	it('stops at the minimum rather than dragging the panel along behind it', () => {
		const squashed = resized(from, 'nw', 1000, 1000);
		expect(squashed.width).toBe(MIN_WIDTH);
		expect(squashed.height).toBe(MIN_HEIGHT);
		expect(squashed.x, 'it kept moving after it stopped shrinking').toBe(
			from.x + from.width - MIN_WIDTH
		);
		expect(squashed.y).toBe(from.y + from.height - MIN_HEIGHT);
	});
});

describe('the one fact carried back out of the panel', () => {
	it('is answered once and then forgotten', () => {
		handover.wasPaused('a-clip');

		expect(handover.take('a-clip')).toBe(true);
		expect(handover.take('a-clip'), 'the flag survived being read').toBe(false);
	});

	it('is not answered for a different clip', () => {
		handover.wasPaused('a-clip');

		expect(handover.take('b-clip'), 'a stale flag paused something else').toBe(false);
		expect(handover.take('a-clip'), 'asking about another clip consumed it').toBe(true);
	});

	it('says nothing when nothing was handed back', () => {
		expect(handover.take('a-clip')).toBe(false);
	});
});

describe('fitting the panel to the picture', () => {
	it('comes out the shape of the picture', () => {
		const fitted = shapedTo(
			{ x: 10, y: 20, width: 300, height: 300 },
			{ width: 1920, height: 1080 }
		);

		expect(fitted.width / fitted.height).toBeCloseTo(16 / 9, 2);
	});

	it('keeps about as much panel as there was', () => {
		const before = { x: 0, y: 0, width: 600, height: 400 };

		const fitted = shapedTo(before, { width: 1080, height: 1920 });

		expect(fitted.width * fitted.height).toBeCloseTo(before.width * before.height, -3);
	});

	it('makes a portrait clip taller than it is wide', () => {
		const fitted = shapedTo({ x: 0, y: 0, width: 384, height: 216 }, { width: 1080, height: 1920 });

		expect(fitted.height).toBeGreaterThan(fitted.width);
	});

	it('keeps the shape rather than the size when the panel would be too small', () => {
		const fitted = shapedTo({ x: 0, y: 0, width: 384, height: 216 }, { width: 1968, height: 3840 });

		expect(fitted.width * fitted.height).toBeGreaterThanOrEqual(MIN_WIDTH * MIN_HEIGHT - 1);
		expect(Math.min(fitted.width, fitted.height)).toBeGreaterThanOrEqual(MIN_HEIGHT - 1);
		expect(fitted.width / fitted.height).toBeCloseTo(1968 / 3840, 2);
	});

	it('keeps the shape of a wide clip that would be too short', () => {
		const fitted = shapedTo({ x: 0, y: 0, width: 100, height: 40 }, { width: 1920, height: 1080 });

		expect(fitted.height).toBeGreaterThanOrEqual(MIN_HEIGHT);
		expect(fitted.width / fitted.height).toBeCloseTo(16 / 9, 2);
	});

	it('leaves the panel where it is', () => {
		const fitted = shapedTo(
			{ x: 120, y: 64, width: 384, height: 216 },
			{ width: 800, height: 600 }
		);

		expect(fitted.x).toBe(120);
		expect(fitted.y).toBe(64);
	});

	it('keeps a resting panel in its corner when a tall picture arrives', () => {
		const within = { width: 1600, height: 1000 };
		const resting = restingPlace(within);

		const fitted = shapedTo(resting, { width: 375, height: 666 }, within);

		expect(fitted.height).toBeGreaterThan(fitted.width);
		expect(fitted.x + fitted.width).toBe(resting.x + resting.width);
		expect(fitted.y + fitted.height).toBe(resting.y + resting.height);
	});

	it('reopens a panel left tall the size and place it was left', () => {
		const within = { width: 1280, height: 1000 };
		const tall = { x: 1077, y: 651, width: 187, height: 333 };
		mini.takesTheShape(187 / 333);
		mini.settle(tall, within);
		mini.close();

		mini.open({ id: 'next', mediaType: 'gif' }, within);

		expect(mini.place).toEqual(tall);
	});

	it('keeps a panel up in the top left where it is when given the window', () => {
		const fitted = shapedTo(
			{ x: 120, y: 64, width: 384, height: 216 },
			{ width: 375, height: 666 },
			{ width: 1600, height: 1000 }
		);

		expect(fitted.x).toBe(120);
		expect(fitted.y).toBe(64);
	});

	it('leaves a picture with no size alone', () => {
		const before = { x: 5, y: 6, width: 384, height: 216 };

		expect(shapedTo(before, { width: 0, height: 0 })).toEqual(before);
	});
});

describe('a resize that keeps the shape', () => {
	const WIDE = 16 / 9;
	const TALL = 1080 / 1920;
	const START = { x: 100, y: 100, width: 400, height: 300 };

	it('is unchanged when there is no shape to keep', () => {
		expect(resized(START, 'e', 80, 0)).toEqual(resized(START, 'e', 80, 0, undefined));
	});

	it('follows the width when a side is dragged', () => {
		const after = resized(START, 'e', 80, 0, WIDE);

		expect(after.width).toBe(480);
		expect(after.width / after.height).toBeCloseTo(WIDE, 2);
	});

	it('follows the height when the top or the bottom is dragged', () => {
		const after = resized(START, 's', 0, 90, WIDE);

		expect(after.height).toBe(390);
		expect(after.width / after.height).toBeCloseTo(WIDE, 2);
	});

	it('follows whichever axis the hand moved further, in PROPORTION, at a corner', () => {
		const after = resized(START, 'se', 40, 45, WIDE);

		expect(after.height).toBe(345);
		expect(after.width / after.height).toBeCloseTo(WIDE, 2);
	});

	it('keeps the corner that was NOT dragged exactly where it was', () => {
		const grown = resized(START, 'se', 80, 0, WIDE);
		expect({ x: grown.x, y: grown.y }).toEqual({ x: 100, y: 100 });

		const pulled = resized(START, 'nw', -80, 0, WIDE);
		expect(pulled.x).toBe(100 - 80);
		expect(pulled.x + pulled.width).toBe(START.x + START.width);
	});

	it('grows rather than losing the shape at the smallest panel', () => {
		const after = resized({ x: 0, y: 0, width: 260, height: 300 }, 'w', 200, 0, TALL);

		expect(after.width * after.height).toBeGreaterThanOrEqual(MIN_WIDTH * MIN_HEIGHT - 1);
		expect(Math.min(after.width, after.height)).toBeGreaterThanOrEqual(MIN_HEIGHT - 1);
		expect(after.width / after.height).toBeCloseTo(TALL, 2);
	});

	it('refuses a shape that is not one', () => {
		expect(resized(START, 'e', 80, 0, 0)).toEqual(resized(START, 'e', 80, 0));
	});
});

describe('the panel never grows bars back', () => {
	const TALL = 1080 / 1920;
	const WIDE = 16 / 9;
	const SMALL_WINDOW = { width: 1000, height: 500 };

	it('keeps the shape when a drag runs into the bottom of the screen', () => {
		const asked = { x: 0, y: 0, width: 600, height: 1067 };
		const landed = fit(asked, SMALL_WINDOW, TALL);

		expect(landed.height).toBeLessThanOrEqual(SMALL_WINDOW.height);
		expect(landed.width / landed.height).toBeCloseTo(TALL, 2);
	});

	it('keeps the shape when a drag runs into the side', () => {
		const landed = fit({ x: 0, y: 0, width: 4000, height: 2250 }, SMALL_WINDOW, WIDE);

		expect(landed.width).toBeLessThanOrEqual(SMALL_WINDOW.width);
		expect(landed.width / landed.height).toBeCloseTo(WIDE, 2);
	});

	it('a tall panel and a wide one of the same shape reach the same smallest size', () => {
		const tall = fit({ x: 0, y: 0, width: 1, height: 1 }, SMALL_WINDOW, TALL);
		const wide = fit({ x: 0, y: 0, width: 1, height: 1 }, SMALL_WINDOW, WIDE);

		expect(tall.width * tall.height).toBeCloseTo(wide.width * wide.height, -3);
	});

	it('leaves a panel with no shape clamped side by side', () => {
		const landed = fit({ x: 0, y: 0, width: 4000, height: 4000 }, SMALL_WINDOW);

		expect(landed.width).toBe(SMALL_WINDOW.width);
		expect(landed.height).toBe(SMALL_WINDOW.height);
	});
});

describe('Hidden shutting on what is in it', () => {
	const CLIP = { id: 'c1', mediaType: 'video', art: 'a', poster: '/p', sprite: null, at: 8 };

	it('keeps the id alone, and the bar it was in', () => {
		mini.open(CLIP, WINDOW, { bar: true });

		mini.veil('c1');

		expect(mini.asset).toEqual({ id: 'c1', concealed: true });
		expect(mini.bar).toBe(true);
	});

	it('leaves another file alone', () => {
		mini.open(CLIP, WINDOW);

		mini.veil('c2');
		mini.unveil({ id: 'c1', mediaType: 'image' });

		expect(mini.asset).toEqual(CLIP);
	});

	it('takes the whole file back only for the one it veiled', () => {
		mini.open(CLIP, WINDOW);
		mini.veil('c1');

		mini.unveil(CLIP);

		expect(mini.asset).toEqual(CLIP);
	});
});
