/* Where the player's own window opens: its last place on the display Sift is on, always wholly on
 * a display that is there now. */

import { describe, expect, it } from 'vitest';

import { isPlace, MIN_HEIGHT, MIN_WIDTH, placeFor, pulledOnto, remembered } from './popout-place';

const LEFT = { id: 1, workArea: { x: 0, y: 0, width: 1920, height: 1040 } };
const RIGHT = { id: 2, workArea: { x: 1920, y: 0, width: 2560, height: 1400 } };

describe('a place', () => {
	it('is the one kept for the display Sift is on', () => {
		const saved = [
			{ display: 2, x: 2000, y: 100, width: 800, height: 450 },
			{ display: 1, x: 40, y: 60, width: 640, height: 360 }
		];
		expect(placeFor(saved, LEFT, null)).toEqual({ x: 40, y: 60, width: 640, height: 360 });
		expect(placeFor(saved, RIGHT, null)).toEqual({ x: 2000, y: 100, width: 800, height: 450 });
	});

	it('is pulled wholly onto the display when the display has shrunk under it', () => {
		const saved = [{ display: 2, x: 4000, y: 1200, width: 800, height: 450 }];
		const small = { id: 2, workArea: { x: 1920, y: 0, width: 1280, height: 720 } };
		expect(placeFor(saved, small, null)).toEqual({ x: 2400, y: 270, width: 800, height: 450 });
	});

	it('is the lower right of the display when the display it was kept for is gone', () => {
		const saved = [{ display: 2, x: 2000, y: 100, width: 800, height: 450 }];
		expect(placeFor(saved, LEFT, 16 / 9)).toEqual({ x: 1424, y: 754, width: 480, height: 270 });
	});

	it('follows the file-s shape when there is none kept', () => {
		const tall = placeFor([], LEFT, 9 / 16);
		expect(tall.height).toBeGreaterThan(tall.width);
	});

	it('is never smaller than the window may be, nor bigger than the display', () => {
		expect(pulledOnto({ x: 0, y: 0, width: 10, height: 10 }, LEFT.workArea)).toMatchObject({
			width: MIN_WIDTH,
			height: MIN_HEIGHT
		});
		expect(pulledOnto({ x: -50, y: -50, width: 9000, height: 9000 }, LEFT.workArea)).toEqual({
			x: 0,
			y: 0,
			width: 1920,
			height: 1040
		});
	});
});

describe('the places kept', () => {
	it('hold one per display, the newest first', () => {
		const one = remembered([], 1, { x: 1, y: 2, width: 400, height: 300 });
		const two = remembered(one, 2, { x: 2000, y: 2, width: 400, height: 300 });
		const again = remembered(two, 1, { x: 9, y: 9, width: 500, height: 300 });
		expect(again.map((place) => [place.display, place.x])).toEqual([
			[1, 9],
			[2, 2000]
		]);
	});

	it('are read from a hand-edited file only when every number is a number', () => {
		expect(isPlace({ display: 1, x: 0, y: 0, width: 400, height: 300 })).toBe(true);
		expect(isPlace({ display: 1, x: '0', y: 0, width: 400, height: 300 })).toBe(false);
		expect(isPlace(null)).toBe(false);
	});
});
