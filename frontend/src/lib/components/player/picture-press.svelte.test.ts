/* What a finger's taps on a playing picture mean on a phone; a mouse's press is `Player`'s own test. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { PicturePress } from './picture-press.svelte';
import { TAP_AGAIN_MS } from './taps';

const toggle = vi.fn();
const skip = vi.fn();
const wake = vi.fn();
let showing = true;
let press: PicturePress;
let stop: () => void;

beforeEach(() => {
	vi.useFakeTimers();
	vi.clearAllMocks();
	showing = true;
	phoneWidth.yes = true;
	stop = $effect.root(() => {
		press = new PicturePress({
			video: () => null,
			watching: () => 'a',
			frame: () => ({
				element: null,
				isFullscreen: false,
				get showing() {
					return showing;
				},
				toggleFullscreen: () => {},
				wake,
				hold: () => {},
				plays: () => {},
				alone: false,
				aside: () => {},
				keep: () => {}
			}),
			toggle,
			skip
		});
	});
	flushSync();
});
afterEach(() => {
	stop();
	phoneWidth.yes = false;
	vi.useRealTimers();
});

const LEFT = 0.1;
const MIDDLE = 0.5;
const RIGHT = 0.9;

function tap(at: number, timeStamp = 0, pointerType = 'touch') {
	press.grab(new PointerEvent('pointerdown', { pointerType }));
	const click = new MouseEvent('click', { clientX: window.innerWidth * at });
	Object.defineProperty(click, 'timeStamp', { value: timeStamp });
	press.press(click);
}

it('plays or pauses at once in the middle, where no second tap means anything', () => {
	tap(MIDDLE);
	expect(toggle).toHaveBeenCalledOnce();
	tap(MIDDLE, 100);
	expect(toggle).toHaveBeenCalledTimes(2);
	expect(skip).not.toHaveBeenCalled();
});

it('only brings the controls back where they have gone', () => {
	showing = false;
	tap(MIDDLE);
	vi.runAllTimers();
	expect(wake).toHaveBeenCalledOnce();
	expect(toggle).not.toHaveBeenCalled();
});

it('waits at the sides to see whether a second tap is coming', () => {
	tap(LEFT);
	vi.advanceTimersByTime(TAP_AGAIN_MS - 1);
	expect(toggle).not.toHaveBeenCalled();
	vi.advanceTimersByTime(1);
	expect(toggle).toHaveBeenCalledOnce();
});

it.each([
	['back on the left', LEFT, -10],
	['on on the right', RIGHT, 10]
])('skips ten seconds %s for two taps, and again for each one more', (_way, at, seconds) => {
	tap(at);
	tap(at, 200);
	tap(at, 400);
	vi.runAllTimers();
	expect(skip.mock.calls).toEqual([[seconds], [seconds]]);
	expect(toggle).not.toHaveBeenCalled();
});

it('forgets a tap that is waiting when the player goes', () => {
	tap(LEFT);
	stop();
	vi.runAllTimers();
	expect(toggle).not.toHaveBeenCalled();
});

it('is a press at once for a mouse, and for a finger in a wide window', () => {
	tap(LEFT, 0, 'mouse');
	phoneWidth.yes = false;
	tap(LEFT, 100);
	expect(toggle).toHaveBeenCalledTimes(2);
});
