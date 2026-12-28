// SPDX-License-Identifier: AGPL-3.0-or-later
/* The field a keyboard comes up over, and a phone turned on its side. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { keyboard } from './keyboard.svelte';

const real = { width: window.innerWidth, height: window.innerHeight };
const scrolled = vi.fn();
let stop: () => void;

function size(width: number, height: number): void {
	Object.defineProperty(window, 'innerWidth', { configurable: true, value: width });
	Object.defineProperty(window, 'innerHeight', { configurable: true, value: height });
	window.dispatchEvent(new Event('resize'));
}

beforeEach(() => {
	scrolled.mockReset();
	size(390, 800);
	stop = keyboard.watch();
	const field = document.body.appendChild(document.createElement('input'));
	field.scrollIntoView = scrolled;
	field.focus();
});

afterEach(() => {
	stop();
	document.body.innerHTML = '';
	size(real.width, real.height);
});

it('is scrolled into view as the keyboard comes up, and again only when its height moves', () => {
	size(390, 500);
	expect(scrolled.mock.calls).toEqual([[{ block: 'nearest', inline: 'nearest' }]]);
	size(390, 500);
	expect(scrolled).toHaveBeenCalledTimes(1);
	size(390, 460);
	expect(scrolled).toHaveBeenCalledTimes(2);
});

it('is not taken for a keyboard when the phone is turned, and one is still seen after', () => {
	size(800, 390);
	expect(keyboard.up).toBe(false);
	size(800, 200);
	expect(keyboard.up).toBe(true);
});

it('is seen where the window itself gives way to it, and the visual viewport with it', () => {
	stop();
	const view = Object.assign(new EventTarget(), { height: 800 });
	Object.defineProperty(window, 'visualViewport', { configurable: true, value: view });
	try {
		stop = keyboard.watch();
		const give = (height: number) => {
			view.height = height;
			size(390, height);
			view.dispatchEvent(new Event('resize'));
		};
		give(500);
		expect(keyboard.up).toBe(true);
		give(800);
		expect(keyboard.up).toBe(false);
	} finally {
		Object.defineProperty(window, 'visualViewport', { configurable: true, value: undefined });
	}
});
