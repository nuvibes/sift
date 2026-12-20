import { pressWithMouse } from '../../../test-setup';
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Select from './Select.svelte';

/* A row that is read and never chosen: dimmed with its note, reached by the keys, and a press on
   it, by pointer or by Enter, leaves the answer as it was. */

let showing: Record<string, unknown> | null = null;
let host: HTMLElement;

const OPTIONS = [
	{ value: 'media', label: 'Media' },
	{
		value: 'greyed:cover',
		label: 'Has a cover photo',
		note: 'a file is its own picture',
		unavailable: true
	}
];

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

function show(told: string[]) {
	host = document.createElement('div');
	document.body.append(host);
	showing = mount(Select, {
		target: host,
		props: {
			options: OPTIONS,
			value: 'media',
			label: 'What this column shows',
			onValueChange: (next: string) => told.push(next)
		}
	});
	flushSync();
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select'));
	flushSync();
}

function row(): HTMLElement {
	const found = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find((one) =>
		one.textContent?.includes('Has a cover photo')
	);
	expect(found, 'the greyed row is not drawn').toBeTruthy();
	return found!;
}

afterEach(() => {
	if (showing) unmount(showing);
	showing = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('an unavailable row', () => {
	it('is drawn dimmed with its reason, and said to be unavailable', () => {
		show([]);
		const greyed = row();
		expect(greyed.textContent).toContain('a file is its own picture');
		expect(greyed.getAttribute('aria-disabled')).toBe('true');
		expect(greyed.hasAttribute('data-unavailable')).toBe(true);
		// Not the library's disabled: that would take the row out of the keys' reach.
		expect(greyed.hasAttribute('data-disabled')).toBe(false);
	});

	it('is never chosen by a press', () => {
		const told: string[] = [];
		show(told);
		pressWithMouse(row());
		flushSync();
		expect(told).toEqual([]);
		expect(host.textContent).toContain('Media');
	});

	it('is never chosen by Enter on it', () => {
		const told: string[] = [];
		show(told);
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		const key = (name: string) => {
			trigger.dispatchEvent(
				new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true })
			);
			flushSync();
		};
		// The keys reach it: the arrow lands on the greyed row as on any other.
		for (const name of ['ArrowDown', 'Home', 'ArrowDown']) key(name);
		expect(row().hasAttribute('data-highlighted')).toBe(true);
		key('Enter');
		expect(told).toEqual([]);
		expect(row().hasAttribute('data-highlighted')).toBe(true);
	});
});
