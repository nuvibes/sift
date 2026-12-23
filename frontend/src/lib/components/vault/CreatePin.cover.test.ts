/* A PIN that was not saved: why it was not, what is kept in the boxes, and closing without one. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import CreatePin from './CreatePin.svelte';

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vaultPrompt.creating = 'first';
	drawn = mount(CreatePin, { target: document.body }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	vaultPrompt.creating = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const password = () => document.querySelector<HTMLInputElement>('input[type="password"]')!;
const pin = () => document.querySelector<HTMLInputElement>('.pin-box input')!;
const said = () => document.querySelector('[role="alert"]')?.textContent?.trim();
const save = () =>
	[...document.querySelectorAll<HTMLButtonElement>('form button')].find(
		(one) => words(one) === 'Save PIN'
	);

async function submit() {
	for (const [box, value] of [
		[password(), 'the password'],
		[pin(), '246810']
	] as const) {
		box.value = value;
		box.dispatchEvent(new Event('input', { bubbles: true }));
	}
	flushSync();
	document
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

describe('a PIN that was not saved', () => {
	it('is asked for again, the password kept, when the server says it is not one', async () => {
		vi.spyOn(vault, 'setPin').mockResolvedValue('not-a-pin');

		await submit();

		expect(said()).toBe('A PIN is 6 digits.');
		expect(pin().value).toBe('');
		expect(password().value).toBe('the password');
		expect(vaultPrompt.creating).toBe('first');
	});

	it('keeps both when Sift could not be reached, ready to save again', async () => {
		vi.spyOn(vault, 'setPin').mockRejectedValue(new TypeError('Failed to fetch'));

		await submit();

		expect(said()).toBe("Sift couldn't be reached. Try again.");
		expect([password().value, pin().value]).toEqual(['the password', '246810']);
		expect(save()?.disabled).toBe(false);
		expect(vaultPrompt.creating).toBe('first');
	});
});

it('is no longer asked for once it is closed without one', async () => {
	const setPin = vi.spyOn(vault, 'setPin');
	const cancel = [...document.querySelectorAll<HTMLButtonElement>('form button')].find(
		(one) => words(one) === 'Cancel'
	);

	cancel!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(vaultPrompt.creating).toBeNull();
	});

	expect(setPin).not.toHaveBeenCalled();
});
