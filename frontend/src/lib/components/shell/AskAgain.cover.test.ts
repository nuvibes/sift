import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { askAgain } from '$lib/shell/ask-again.svelte';
import AskAgain from './AskAgain.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	askAgain.settle(false);
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const box = () => document.querySelector<HTMLInputElement>('input[name="password"]');

async function open(): Promise<HTMLInputElement> {
	return vi.waitFor(() => {
		flushSync();
		expect(box()).not.toBeNull();
		return box()!;
	});
}

it('answers no on Cancel, sends nothing, and forgets what was typed', async () => {
	const post = vi.spyOn(api, 'post');
	drawn = mount(AskAgain, { target: document.body }) as Record<string, unknown>;
	const given = askAgain.ask();
	const typed = await open();
	typed.value = 'pebble-7';
	typed.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();

	[...document.querySelectorAll('button')].find((one) => words(one) === 'Cancel')!.click();

	await expect(given).resolves.toBe(false);
	expect(post).not.toHaveBeenCalled();
	await vi.waitFor(() => {
		flushSync();
		expect(box()).toBeNull();
	});

	void askAgain.ask();
	expect((await open()).value).toBe('');
});
