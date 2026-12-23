import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { DISMISS_AFTER_MS, toasts } from '$lib/shell/toasts.svelte';
import Toaster from './Toaster.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown>;
let undone: ReturnType<typeof vi.fn<() => void>>;
let id: number;

beforeEach(() => {
	vi.useFakeTimers();
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(Toaster, { target: host }) as Record<string, unknown>;
	undone = vi.fn<() => void>();
	id = toasts.show('Moved 3 files', { action: { label: 'Undo', run: undone } });
	flushSync();
});

afterEach(() => {
	toasts.clear();
	flushSync();
	void unmount(mounted);
	host.remove();
	vi.useRealTimers();
});

const toast = () => host.querySelector<HTMLElement>('.toast')!;
const undo = () => host.querySelector<HTMLButtonElement>('.action')!;

function pointer(kind: 'pointerenter' | 'pointerleave'): void {
	toast().dispatchEvent(new PointerEvent(kind));
}

function pass(ms: number): void {
	vi.advanceTimersByTime(ms);
	flushSync();
}

describe('the clock of a toast', () => {
	it('stops under the pointer and gives back only the time that was left', () => {
		pass(DISMISS_AFTER_MS - 1000);
		pointer('pointerenter');
		pass(DISMISS_AFTER_MS * 5);
		expect(toasts.has(id)).toBe(true);

		pointer('pointerleave');
		pass(999);
		expect(toasts.has(id)).toBe(true);
		pass(1);
		expect(toasts.has(id)).toBe(false);
	});

	it('stops while the keyboard is on Undo, which still works, and runs once focus leaves', () => {
		undo().focus();
		pass(DISMISS_AFTER_MS * 5);
		expect(toasts.has(id)).toBe(true);

		undo().blur();
		pass(DISMISS_AFTER_MS - 1);
		expect(toasts.has(id)).toBe(true);
		undo().focus();
		undo().click();
		flushSync();

		expect(undone).toHaveBeenCalledOnce();
		expect(toasts.has(id)).toBe(false);
	});

	it('stays stopped when the pointer leaves with the keyboard still inside', () => {
		pointer('pointerenter');
		undo().focus();
		pointer('pointerleave');
		pass(DISMISS_AFTER_MS * 5);
		expect(toasts.has(id)).toBe(true);

		undo().blur();
		pass(DISMISS_AFTER_MS);
		expect(toasts.has(id)).toBe(false);
	});
});
