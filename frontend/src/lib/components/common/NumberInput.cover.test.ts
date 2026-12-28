// SPDX-License-Identifier: AGPL-3.0-or-later
/* Zero under its own name, and a number read in another unit, from the menu and from a phone's
   sheet. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { ladderFor } from '$lib/shell/units';
import { pressWithMouse } from '../../../test-setup';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import NumberInput from './NumberInput.svelte';
import { phoneWidth } from './phone-width.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onchange = vi.fn();

function draw(props: Omit<ComponentProps<typeof NumberInput>, 'onchange'>): void {
	drawn = mount(NumberInput, { target: host, props: { onchange, ...props } }) as Record<
		string,
		unknown
	>;
	flushSync();
}

const box = () => host.querySelector('input')!;
const unit = () => words(host.querySelector('.unit-word'));
const menu = () => document.querySelector<HTMLElement>('.ui-menu');

function type(text: string): void {
	box().value = text;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function leave(): void {
	box().dispatchEvent(new Event('blur'));
	flushSync();
}

function open(): void {
	host
		.querySelector('.unit-door')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
}

function rowOf(label: string): HTMLElement {
	const found = [...menu()!.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`no ${label} among ${words(menu())}`);
	return found;
}

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
	onchange.mockReset();
});

describe('a box whose zero has a name', () => {
	it('chooses that name when it is emptied', () => {
		draw({ value: 12, automatic: 'Automatic' });
		type(' ');
		leave();
		expect(onchange).toHaveBeenCalledExactlyOnceWith(0);
	});

	it('empties for typing when it is entered, and saves nothing when it is left so', () => {
		draw({ value: 0, automatic: 'Automatic' });
		expect(box().value).toBe('Automatic');
		box().dispatchEvent(new Event('focus'));
		flushSync();
		expect(box().value).toBe('');
		leave();
		expect(box().value).toBe('Automatic');
		expect(onchange).not.toHaveBeenCalled();
	});
});

describe('the unit a number is read in', () => {
	const stored = { value: 90, units: ladderFor('sec') };

	it('changes what the box reads and saves nothing, half typed or not', async () => {
		draw(stored);
		expect([box().value, unit()]).toEqual(['90', 'sec']);
		type('75');
		open();
		pressWithMouse(rowOf('min'));
		await vi.waitFor(() => {
			flushSync();
			expect([box().value, unit()]).toEqual(['1.5', 'min']);
		});
		expect(onchange).not.toHaveBeenCalled();
	});

	it('is what is typed next, turned back into the stored unit', async () => {
		draw(stored);
		open();
		pressWithMouse(rowOf('min'));
		await vi.waitFor(() => {
			flushSync();
			expect(unit()).toBe('min');
		});
		type('2.5');
		leave();
		expect(onchange).toHaveBeenCalledExactlyOnceWith(150);
	});

	describe('on a phone', () => {
		beforeEach(() => {
			phoneWidth.yes = true;
			hasCloseWatcher();
			draw(stored);
			open();
		});

		it('is chosen from a sheet that says what it is', async () => {
			expect(menu()?.classList.contains('menu-sheet')).toBe(true);
			expect(words(menu()!.querySelector('.menu-sheet-head'))).toBe('Unit');
			pressWithMouse(rowOf('hours'));
			await vi.waitFor(() => {
				flushSync();
				expect(unit()).toBe('hours');
			});
			expect(onchange).not.toHaveBeenCalled();
		});

		it.each([
			[
				'its Close',
				() => menu()!.querySelector<HTMLButtonElement>('button[aria-label="Close"]')!.click()
			],
			['Back', () => void pressBack()]
		])('is left alone by %s, which shuts the sheet', async (_name, goes) => {
			goes();
			await vi.waitFor(() => {
				flushSync();
				expect(menu()).toBeNull();
			});
			expect(unit()).toBe('sec');
		});

		it('is not chosen by the end of the tap that opened the sheet', () => {
			const row = rowOf('hours');
			row.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, cancelable: true }));
			row.dispatchEvent(
				new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, detail: 1 })
			);
			flushSync();
			expect(unit()).toBe('sec');
			expect(menu()).not.toBeNull();
		});

		it('is left alone by a pull down on the head, which shuts the sheet', async () => {
			const head = menu()!.querySelector('.menu-sheet-head')!;
			const touch = { bubbles: true, isPrimary: true, pointerId: 1, pointerType: 'touch' };
			head.dispatchEvent(new PointerEvent('pointerdown', { ...touch, clientX: 50, clientY: 100 }));
			head.dispatchEvent(new PointerEvent('pointerup', { ...touch, clientX: 50, clientY: 300 }));
			await vi.waitFor(() => {
				flushSync();
				expect(menu()).toBeNull();
			});
			expect(unit()).toBe('sec');
		});
	});
});
