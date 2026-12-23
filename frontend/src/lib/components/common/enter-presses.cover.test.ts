import { afterEach, describe, expect, it, vi } from 'vitest';

import { onEnter } from './enter-presses';

afterEach(() => {
	document.body.innerHTML = '';
});

/** A one-line box on a page with the handler on it, as a screen draws one. */
function box(handler: (event: KeyboardEvent) => void, inside: Element = document.body) {
	const input = inside.appendChild(document.createElement('input'));
	input.addEventListener('keydown', handler);
	return input;
}

function press(target: Element, init: KeyboardEventInit = {}): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key: 'Enter',
		bubbles: true,
		cancelable: true,
		...init
	});
	target.dispatchEvent(event);
	return event;
}

describe('Enter in a one-line box on a page', () => {
	it('does the act beside it once, and takes the key', () => {
		const act = vi.fn();

		const event = press(box(onEnter(act)));

		expect(act).toHaveBeenCalledOnce();
		expect(event.defaultPrevented).toBe(true);
	});

	it('does nothing until the press beside it could be pressed', () => {
		const act = vi.fn();
		let ready = false;
		const input = box(onEnter(act, () => ready));

		expect(press(input).defaultPrevented).toBe(false);
		expect(act).not.toHaveBeenCalled();

		ready = true;
		press(input);
		expect(act).toHaveBeenCalledOnce();
	});

	it('leaves other keys, a held modifier and a word still being composed alone', () => {
		const act = vi.fn();
		const input = box(onEnter(act));

		press(input, { key: 'a' });
		press(input, { ctrlKey: true });
		press(input, { isComposing: true });

		expect(act).not.toHaveBeenCalled();
	});

	it('leaves the key to the form a box is in', () => {
		const act = vi.fn();
		const form = document.body.appendChild(document.createElement('form'));

		const event = press(box(onEnter(act), form));

		expect(act).not.toHaveBeenCalled();
		expect(event.defaultPrevented).toBe(false);
	});
});
