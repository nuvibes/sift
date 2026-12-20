/* A cell's start: poster on screen, or a hold let go, to the first `playing`; once; never hidden. */

import { afterEach, describe, expect, it } from 'vitest';
import { StartClock } from './start-clock';

let now = 0;
const clock = () => new StartClock(() => now);

function visibility(state: 'visible' | 'hidden'): void {
	Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
}

afterEach(() => {
	now = 0;
	visibility('visible');
});

describe('a start', () => {
	it('is the time from the poster on screen to playing, said once', () => {
		const start = clock();
		now = 1_000;
		start.shown('a', false);
		now = 1_830;
		expect(start.playing('a')).toBe(830);
		// A stall and a second `playing` later is not a start.
		now = 9_000;
		expect(start.playing('a')).toBeNull();
	});

	it('is measured from when the file is shown, however long before it was planned', () => {
		const start = clock();
		now = 60_000;
		start.shown('planned-long-ago', false);
		now = 60_400;
		expect(start.playing('planned-long-ago')).toBe(400);
	});

	it('is dropped when the tab was hidden on the way', () => {
		const start = clock();
		start.shown('a', false);
		start.hidden();
		now = 300;
		expect(start.playing('a')).toBeNull();
	});

	it('is dropped when the tab was already hidden as the poster came', () => {
		visibility('hidden');
		const start = clock();
		start.shown('a', false);
		now = 300;
		expect(start.playing('a')).toBeNull();
	});

	it('counts from a hold let go, not from the poster of a wall opened held', () => {
		const start = clock();
		start.shown('a', true);
		now = 50_000;
		start.held(false);
		now = 50_250;
		expect(start.playing('a')).toBe(250);
	});

	it('is none when the hold was never let go', () => {
		const start = clock();
		start.shown('a', false);
		start.held(true);
		now = 700;
		expect(start.playing('a')).toBeNull();
	});

	it('belongs to the file shown, not to one before it', () => {
		const start = clock();
		start.shown('a', false);
		start.shown('b', false);
		expect(start.playing('a')).toBeNull();
		start.held(false);
		now = 90;
		expect(start.playing('b')).toBe(90);
	});
});
