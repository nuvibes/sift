/* The PIN box when Sift does not answer. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { vault } from '$lib/shell/vault.svelte';
import PinPrompt from './PinPrompt.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const box = () => document.querySelector<HTMLInputElement>('.pin-box input')!;
const show = () =>
	[...document.querySelectorAll<HTMLButtonElement>('form button')].find(
		(one) => words(one) === 'Show'
	);

async function enter(pin: string) {
	box().value = pin;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	document
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

it('stays, says Sift could not be reached and takes the PIN again', async () => {
	const unlock = vi
		.spyOn(vault, 'unlock')
		.mockRejectedValueOnce(new TypeError('Failed to fetch'))
		.mockResolvedValueOnce(null);
	const onunlocked = vi.fn();
	drawn = mount(PinPrompt, {
		target: document.body,
		props: { open: true, onunlocked }
	}) as Record<string, unknown>;
	flushSync();

	await enter('246810');

	expect(document.querySelector('[role="alert"]')?.textContent).toBe(
		"Sift couldn't be reached. Try again."
	);
	expect(box().value).toBe('');
	expect(box().disabled).toBe(false);
	expect(show()).toBeDefined();
	expect(onunlocked).not.toHaveBeenCalled();

	await enter('246810');
	expect(unlock).toHaveBeenCalledTimes(2);
	expect(onunlocked).toHaveBeenCalledTimes(1);
});
