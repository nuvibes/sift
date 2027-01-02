import { flushSync, mount, unmount, type ComponentProps } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { words } from '$lib/design/testing.svelte';
import SheetHead from './SheetHead.svelte';

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

function draw(props: Partial<ComponentProps<typeof SheetHead>> = {}) {
	const onclose = vi.fn();
	drawn = mount(SheetHead, {
		target: document.body.appendChild(document.createElement('div')),
		props: { title: 'More for this file', onclose, ...props }
	});
	flushSync();
	return { onclose, head: document.querySelector<HTMLElement>('.menu-sheet-head')! };
}

const press = (name: string) =>
	document.querySelector<HTMLButtonElement>(`button[aria-label="${name}"]`);

function strokeDown(head: HTMLElement): void {
	const finger = { bubbles: true, pointerType: 'touch', isPrimary: true, pointerId: 1 };
	head.dispatchEvent(new PointerEvent('pointerdown', { ...finger, clientY: 300 }));
	head.dispatchEvent(new PointerEvent('pointerup', { ...finger, clientY: 500 }));
}

describe('SheetHead', () => {
	it('says whose sheet it is, under a handle, and closes by its press and by a stroke', () => {
		const { head, onclose } = draw();
		expect(words(head)).toBe('More for this file');
		expect(head.querySelector('.handle')).not.toBeNull();
		expect(press('Back')).toBeNull();
		press('Close')!.click();
		expect(onclose).toHaveBeenCalledTimes(1);
		strokeDown(head);
		expect(onclose).toHaveBeenCalledTimes(2);
	});

	it('goes back without closing where there is somewhere to go back to', () => {
		const onback = vi.fn();
		const { onclose } = draw({ onback });
		press('Back')!.click();
		expect(onback).toHaveBeenCalledOnce();
		expect(onclose).not.toHaveBeenCalled();
	});

	it('is buttons over a dialog, and rows over a menu', () => {
		draw({ onback: vi.fn() });
		expect(press('Close')!.getAttribute('role')).toBeNull();
		void unmount(drawn!);
		draw({ onback: vi.fn(), inMenu: true });
		for (const name of ['Back', 'Close'])
			expect(press(name)!.getAttribute('role')).toBe('menuitem');
	});

	it('leaves the focus to what the sheet holds', () => {
		draw({ onback: vi.fn() });
		expect(press('Back')!.tabIndex).toBe(-1);
		expect(press('Close')!.tabIndex).toBe(-1);
	});

	it('cannot be closed while its work runs, nor by a stroke on its way out', () => {
		const held = draw({ held: true });
		expect(press('Close')).toBeNull();
		strokeDown(held.head);
		expect(held.onclose).not.toHaveBeenCalled();
		void unmount(drawn!);
		document.body.innerHTML = '';

		const leaving = draw({ live: false });
		strokeDown(leaving.head);
		expect(leaving.onclose).not.toHaveBeenCalled();
	});
});
