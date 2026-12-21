/* A pin on every row of a list that keeps pins: pressed with the mouse or with the key, it pins and
 * never also chooses. */

import { pressWithMouse } from '../../../test-setup';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Select from './Select.svelte';
import { pinnedFirst, togglePin } from '$lib/components/shell/filter-pins';

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const OPTIONS = [
	{ value: 'people', label: 'People' },
	{ value: 'rating', label: 'Rating' },
	{ value: 'tags', label: 'Tags' }
];

let showing: Record<string, unknown> | null = null;
let host: HTMLElement;

function show(pinned: string[]) {
	const toggle = vi.fn();
	const chosen = vi.fn();
	host = document.createElement('div');
	document.body.append(host);
	showing = mount(Select, {
		target: host,
		props: {
			options: OPTIONS,
			value: 'people',
			label: 'What this column shows',
			onValueChange: chosen,
			pins: { pinned: (value: string) => pinned.includes(value), toggle }
		}
	});
	flushSync();
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select'));
	flushSync();
	return { toggle, chosen };
}

afterEach(() => {
	if (showing) unmount(showing);
	showing = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('pins in a list', () => {
	it('pins the row its pin is on and chooses nothing', () => {
		const { toggle, chosen } = show(['tags']);
		const rows = [...document.querySelectorAll<HTMLElement>('.ui-select-item')];
		expect(rows.map((row) => row.querySelector('.ui-select-pin.pinned') !== null)).toEqual([
			false,
			false,
			true
		]);
		pressWithMouse(rows[1].querySelector<HTMLElement>('.ui-select-pin'));
		flushSync();
		expect(toggle).toHaveBeenCalledWith('rating');
		expect(chosen).not.toHaveBeenCalled();
	});

	it('pins the highlighted row from the keyboard', () => {
		const { toggle, chosen } = show([]);
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		for (const key of ['ArrowDown', 'Home', 'ArrowDown']) {
			trigger.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
			flushSync();
		}
		const lit = document.querySelector<HTMLElement>('.ui-select-item[data-highlighted]')!;
		expect(lit.getAttribute('data-value')).toBe('rating');
		// On the trigger: focus stays there while the arrows move the highlight.
		trigger.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'p', ctrlKey: true, bubbles: true, cancelable: true })
		);
		flushSync();
		expect(toggle).toHaveBeenCalledWith('rating');
		expect(chosen).not.toHaveBeenCalled();
	});
});

describe('the order pins give a list', () => {
	it('puts the pinned first in the order pinned and skips a pin the list lacks', () => {
		const order = pinnedFirst(OPTIONS, ['tags', 'gone', 'people']).map((one) => one.value);
		expect(order).toEqual(['tags', 'people', 'rating']);
	});

	it('pins at the end and unpins in place', () => {
		expect(togglePin(['tags'], 'people')).toEqual(['tags', 'people']);
		expect(togglePin(['tags', 'people'], 'tags')).toEqual(['people']);
	});
});
