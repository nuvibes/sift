// SPDX-License-Identifier: AGPL-3.0-or-later
/* A Hint held up by its own small press, and let go. */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import HintPress from './HintPress.svelte';

let shown: ReturnType<typeof mount>;
let button: HTMLButtonElement;

beforeEach(() => {
	vi.useFakeTimers();
	shown = mount(HintPress, {
		target: document.body,
		props: { heading: 'Shared', sentence: 'Guests can see this.' }
	});
	flushSync();
	button = document.querySelector('button')!;
});

afterEach(() => {
	void unmount(shown);
	vi.useRealTimers();
});

function settle(): void {
	flushSync();
	vi.advanceTimersByTime(500);
	flushSync();
}

const hint = () => document.querySelector('[role="tooltip"]')?.textContent ?? null;

function press(): void {
	button.click();
	settle();
}

function key(name: string): void {
	button.dispatchEvent(new KeyboardEvent('keydown', { key: name, bubbles: true }));
	settle();
}

it('goes on Escape and on no other key, and one press brings it back', () => {
	press();
	expect(hint()).toContain('Guests can see this.');
	key('a');
	expect(hint()).not.toBeNull();
	key('Escape');
	expect(hint()).toBeNull();
	press();
	expect(hint()).toContain('Guests can see this.');
});

it('goes when the press is left', () => {
	press();
	button.dispatchEvent(new FocusEvent('blur'));
	settle();
	expect(hint()).toBeNull();
});
