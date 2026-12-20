import { describe, expect, it } from 'vitest';

import { ARROW_INSET, placeTip, TIP_GAP } from './tip-place';

const ROOM = { width: 1000, height: 800, ceiling: 0 };
const BUBBLE = { width: 120, height: 30 };

describe('placeTip', () => {
	it('sits on the side asked for with the arrow at the control centre', () => {
		const at = placeTip({ left: 400, top: 400, width: 40, height: 40 }, BUBBLE, 'top', ROOM);
		expect(at.side).toBe('top');
		expect(at.y).toBe(400 - 30 - TIP_GAP);
		expect(at.x + at.arrow).toBe(420);
	});

	it('flips to the bottom at the top edge, and the arrow flips with it', () => {
		const at = placeTip({ left: 400, top: 10, width: 40, height: 40 }, BUBBLE, 'top', ROOM);
		expect(at.side).toBe('bottom');
		expect(at.y).toBe(50 + TIP_GAP);
	});

	it('flips to the top at the bottom edge', () => {
		const at = placeTip({ left: 400, top: 770, width: 40, height: 20 }, BUBBLE, 'bottom', ROOM);
		expect(at.side).toBe('top');
	});

	it('flips a side tip to the left at the right edge', () => {
		const at = placeTip({ left: 940, top: 400, width: 40, height: 40 }, BUBBLE, 'right', ROOM);
		expect(at.side).toBe('left');
		expect(at.x).toBe(940 - 120 - TIP_GAP);
		expect(at.y + at.arrow).toBe(420);
	});

	it('keeps pointing at the control when nudged off centre at the left edge', () => {
		const at = placeTip({ left: 2, top: 400, width: 30, height: 30 }, BUBBLE, 'top', ROOM);
		expect(at.x).toBe(4);
		// Centred it would start at -43; nudged right, the arrow moves left to stay over 17.
		expect(at.x + at.arrow).toBe(17);
	});

	it('keeps the arrow off the rounded corner when the control is smaller than the inset', () => {
		const at = placeTip({ left: 0, top: 400, width: 8, height: 8 }, BUBBLE, 'top', ROOM);
		expect(at.arrow).toBe(ARROW_INSET);
	});

	it('reads the ceiling as the top edge', () => {
		const room = { ...ROOM, ceiling: 40 };
		const at = placeTip({ left: 400, top: 70, width: 40, height: 20 }, BUBBLE, 'top', room);
		expect(at.side).toBe('bottom');
	});
});
