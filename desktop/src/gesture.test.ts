import { describe, expect, it } from 'vitest';

import {
	GESTURE_WINDOW_MS,
	notePress,
	takeGesture,
	watchGestures,
	worksAButton,
	type Input,
	type InputSource
} from './gesture';

function contents(): InputSource & {
	fire(type: string, keyCode?: string): void;
} {
	let listener: ((event: unknown, input: Input) => void) | null = null;
	return {
		on(_event, listen) {
			listener = listen;
			return this;
		},
		fire(type, keyCode) {
			listener?.({}, keyCode === undefined ? { type } : { type, keyCode });
		}
	};
}

describe('a press', () => {
	it.each(['mouseDown', 'rawKeyDown', 'keyDown', 'gestureTap', 'touchStart'])(
		'counts for %s',
		(type) => {
			const window = contents();
			watchGestures(window);

			window.fire(type);

			expect(takeGesture(window)).toBe(true);
		}
	);

	it.each(['mouseMove', 'mouseWheel', 'mouseUp', 'keyUp', 'mouseEnter'])(
		'does not count for %s',
		(type) => {
			const window = contents();
			watchGestures(window);

			window.fire(type);

			expect(takeGesture(window)).toBe(false);
		}
	);

	it('is used up by the read it allows', () => {
		const window = {};
		notePress(window, 1000);

		expect(takeGesture(window, 1100)).toBe(true);
		expect(takeGesture(window, 1200)).toBe(false);
	});

	it('lasts the window and no longer', () => {
		const window = {};
		notePress(window, 1000);
		expect(takeGesture(window, 1000 + GESTURE_WINDOW_MS)).toBe(true);

		notePress(window, 1000);
		expect(takeGesture(window, 1001 + GESTURE_WINDOW_MS)).toBe(false);
	});

	it('is never found in a window nobody watched', () => {
		expect(takeGesture({})).toBe(false);
	});

	it.each([
		['mouseDown', undefined],
		['gestureTap', undefined],
		['touchStart', undefined],
		['rawKeyDown', 'Enter'],
		['keyDown', 'Return'],
		['rawKeyDown', 'Space']
	])('works a button for %s %s', (type, key) => {
		const window = contents();
		watchGestures(window);
		window.fire(type, key);
		expect(takeGesture(window, performance.now(), 'button')).toBe(true);
	});

	it('typing a letter is a press, but not one that works a button, and is not used up by asking', () => {
		const window = contents();
		watchGestures(window);
		window.fire('mouseDown');
		window.fire('rawKeyDown', 'A');
		expect(takeGesture(window, performance.now(), 'button')).toBe(false);
		expect(takeGesture(window)).toBe(true);
	});

	it('belongs to the window it happened in', () => {
		const one = {};
		const other = {};
		notePress(one, 1000);

		expect(takeGesture(other, 1100)).toBe(false);
		expect(takeGesture(one, 1100)).toBe(true);
	});
});

it.each([
	[{ type: 'rawKeyDown', key: 'Enter' }, true],
	[{ type: 'rawKeyDown', key: ' ' }, true],
	[{ type: 'rawKeyDown', keyCode: 'Space' }, true],
	[{ type: 'rawKeyDown', key: 'v' }, false]
])('reads the key however the window names it: %o', (input, works) => {
	expect(worksAButton(input)).toBe(works);
});
