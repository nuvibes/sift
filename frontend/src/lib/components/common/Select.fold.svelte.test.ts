import { pressWithMouse } from '../../../test-setup';
import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Select from './Select.svelte';
import { FIRST_FEW } from './first-few';

/* A long run of rows that are read and never chosen shows a first few and a "Show N more" row
   that reveals the next few, by pointer or key, with the list kept open. */

let showing: Record<string, unknown> | null = null;
let host: HTMLElement;

const GREYED = 32;
const OPTIONS = [
	{ value: 'media', label: 'Media' },
	...Array.from({ length: GREYED }, (_, at) => ({
		value: `greyed:${at}`,
		label: `Greyed ${String(at).padStart(2, '0')}`,
		note: 'not on this page yet',
		unavailable: true
	}))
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
			searchable: false,
			onValueChange: (next: string) => told.push(next)
		}
	});
	flushSync();
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select'));
	flushSync();
}

function rows(): HTMLElement[] {
	return [...document.querySelectorAll<HTMLElement>('.ui-select-item')];
}

function greyedShown(): number {
	return rows().filter((one) => one.hasAttribute('data-unavailable')).length;
}

function more(): HTMLElement | undefined {
	return rows().find((one) => /Show \d+ more/.test(one.textContent ?? ''));
}

function isOpen(): boolean {
	return host.querySelector('.ui-select')?.getAttribute('data-state') === 'open';
}

afterEach(() => {
	if (showing) unmount(showing);
	showing = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('a long run of greyed rows', () => {
	it('shows a first few, then one row saying how many more it shows', () => {
		show([]);
		expect(greyedShown()).toBe(FIRST_FEW);
		expect(more()?.textContent).toContain(`Show ${FIRST_FEW} more`);
		// The rows that can be chosen are never folded.
		expect(rows()[0].textContent).toContain('Media');
	});

	it('reveals the next few on a press, keeps the list open, and counts right at each step', () => {
		const told: string[] = [];
		show(told);
		pressWithMouse(more());
		flushSync();
		expect(isOpen()).toBe(true);
		expect(greyedShown()).toBe(2 * FIRST_FEW);
		expect(more()?.textContent).toContain(`Show ${2 * FIRST_FEW} more`);
		pressWithMouse(more());
		flushSync();
		expect(greyedShown()).toBe(4 * FIRST_FEW);
		expect(more()?.textContent).toContain(`Show ${GREYED - 4 * FIRST_FEW} more`);
		pressWithMouse(more());
		flushSync();
		expect(greyedShown()).toBe(GREYED);
		expect(more()).toBeUndefined();
		expect(told).toEqual([]);
	});

	it('is reached by the arrow keys and opened by Enter, the focus staying in the list', () => {
		const told: string[] = [];
		show(told);
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		const key = (name: string) => {
			trigger.dispatchEvent(
				new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true })
			);
			flushSync();
		};
		key('End');
		expect(more()?.hasAttribute('data-highlighted')).toBe(true);
		for (const name of ['ArrowUp', 'ArrowDown']) key(name);
		expect(more()?.hasAttribute('data-highlighted')).toBe(true);
		key('Enter');
		expect(isOpen()).toBe(true);
		expect(greyedShown()).toBe(2 * FIRST_FEW);
		expect(more()?.hasAttribute('data-highlighted')).toBe(true);
		key(' ');
		expect(greyedShown()).toBe(4 * FIRST_FEW);
		key('Enter');
		expect(greyedShown()).toBe(GREYED);
		expect(told).toEqual([]);
	});

	it('folds again when the list is closed and opened', () => {
		show([]);
		pressWithMouse(more());
		flushSync();
		expect(greyedShown()).toBe(2 * FIRST_FEW);
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		pressWithMouse(trigger);
		flushSync();
		if (isOpen()) return expect.fail('the list did not close');
		pressWithMouse(trigger);
		flushSync();
		expect(greyedShown()).toBe(FIRST_FEW);
	});
});
