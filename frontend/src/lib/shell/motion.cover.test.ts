/* The machine's own setting changing under an open app, a list sliding into place, and a curve
 * too flat to solve the quick way. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const system = vi.hoisted(() => {
	const held: { change: ((event: { matches: boolean }) => void) | null } = { change: null };
	window.matchMedia = ((query: string) => ({
		matches: false,
		media: query,
		addEventListener: (_: string, heard: (event: { matches: boolean }) => void) => {
			if (query.includes('prefers-reduced-motion')) held.change = heard;
		},
		removeEventListener: () => {}
	})) as unknown as typeof window.matchMedia;
	return held;
});
const animate = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock('motion', () => ({ animate }));

import {
	bezier,
	measure,
	motion,
	REDUCED_CAP_MS,
	setMotionPreference,
	slide
} from './motion.svelte';

const stamped = () => document.documentElement.dataset.motion;

/** The device's own switch is turned while the app is open. */
function device(reduces: boolean): void {
	if (!system.change) throw new Error('nothing listens to the device');
	system.change({ matches: reduces });
}

beforeEach(() => {
	animate.mockClear();
	localStorage.clear();
});

afterEach(() => {
	device(false);
	setMotionPreference('full');
	localStorage.clear();
	document.body.innerHTML = '';
});

describe('the device changing its mind while the app is open', () => {
	it('is followed at once by somebody who asked for the same as the device', () => {
		setMotionPreference('system');
		expect(stamped()).toBe('full');

		device(true);
		expect(motion.reduced).toBe(true);
		expect(motion.duration(600)).toBe(REDUCED_CAP_MS);
		expect(stamped(), 'the stylesheet was not told').toBe('reduce');

		device(false);
		expect(motion.duration(600)).toBe(600);
		expect(stamped()).toBe('full');
	});

	it('changes nothing for somebody who chose for themselves', () => {
		setMotionPreference('full');
		device(true);
		expect(motion.reduced).toBe(false);
		expect(stamped()).toBe('full');
	});
});

describe('a rearranged list', () => {
	function row(from: [number, number], to: [number, number]): HTMLElement {
		const made = document.body.appendChild(document.createElement('li'));
		vi.spyOn(made, 'getBoundingClientRect')
			.mockReturnValueOnce(new DOMRect(from[0], from[1], 100, 20))
			.mockReturnValue(new DOMRect(to[0], to[1], 100, 20));
		return made;
	}

	it('slides each row that moved from where it was to where it is, and no other', () => {
		const down = row([0, 0], [0, 40]);
		const still = row([0, 20], [0, 20.4]);
		const across = row([10, 40], [0, 0]);
		slide(measure([down, still, across]));

		expect(animate.mock.calls).toEqual([
			[down, { x: [0, 0], y: [-40, 0] }, expect.objectContaining({ duration: 0.14 })],
			[across, { x: [10, 0], y: [40, 0] }, expect.objectContaining({ duration: 0.14 })]
		]);
	});

	it('goes at the pace it is asked for', () => {
		slide(measure([row([0, 0], [0, 40])]), { pace: 'slow' });
		expect(animate).toHaveBeenCalledExactlyOnceWith(
			expect.anything(),
			expect.anything(),
			expect.objectContaining({ duration: 0.32 })
		);
	});
});

describe('a curve that is flat where it is asked about', () => {
	it('is still solved, to the place the curve really is', () => {
		/* Along x this curve is the cube of its parameter, so the answer can be worked out. */
		const curve = bezier([0, 0, 0, 1]);
		for (const x of [0.00005, 0.0001, 0.0002]) {
			const t = Math.cbrt(x);
			expect(curve(x)).toBeCloseTo(3 * (1 - t) * t ** 2 + t ** 3, 4);
		}
	});
});
