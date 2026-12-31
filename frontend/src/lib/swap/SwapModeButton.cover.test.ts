// SPDX-License-Identifier: AGPL-3.0-or-later
/* The way into swap mode and out of it, and what it says of each. */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { session } from '$lib/shell/session.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { SWAP_MODE } from '$lib/tips/hints';
import { swapMode } from './mode.svelte';
import SwapModeButton from './SwapModeButton.svelte';

let shown: ReturnType<typeof mount> | null = null;
const onpressed = vi.fn();

beforeEach(() => {
	vi.useFakeTimers();
});

afterEach(() => {
	if (shown) void unmount(shown);
	shown = null;
	swapMode.leave();
	session.viewer = undefined;
	phoneWidth.yes = false;
	onpressed.mockReset();
	vi.useRealTimers();
});

function draw(role: 'admin' | 'guest'): HTMLButtonElement | null {
	session.viewer = { id: 'u1', role } as typeof session.viewer;
	shown = mount(SwapModeButton, { target: document.body, props: { onpressed } });
	flushSync();
	return document.querySelector('button');
}

function hint(button: HTMLElement): string {
	button.closest('.wrap')?.dispatchEvent(new Event('pointermove', { bubbles: true }));
	vi.advanceTimersByTime(500);
	flushSync();
	return document.querySelector('[role="tooltip"]')?.textContent ?? '';
}

it('goes in and out of the mode, saying beforehand which the press does', () => {
	const button = draw('admin')!;
	expect(hint(button)).toContain(SWAP_MODE.sentence);
	button.click();
	flushSync();
	expect(swapMode.on).toBe(true);
	expect(button.getAttribute('aria-label')).toBe('Deselect all and leave swap mode');

	swapMode.toggle({ kind: 'asset', id: 'a1', name: 'beach' });
	expect(hint(button)).toContain(SWAP_MODE.leaving);
	button.click();
	flushSync();
	expect([swapMode.on, swapMode.picks.length]).toEqual([false, 0]);
	expect(onpressed).toHaveBeenCalledTimes(2);
});

it('is not offered to a guest', () => {
	expect(draw('guest')).toBeNull();
});

it('says its name in words on a phone, in and out of the mode', () => {
	phoneWidth.yes = true;
	const button = draw('admin')!;
	expect(button.querySelector('.label')?.textContent?.trim()).toBe(
		'Choose what to offer in a Swap'
	);
	button.click();
	flushSync();
	expect(swapMode.on).toBe(true);
	expect(button.querySelector('.label')?.textContent?.trim()).toBe(
		'Deselect all and leave swap mode'
	);
});
