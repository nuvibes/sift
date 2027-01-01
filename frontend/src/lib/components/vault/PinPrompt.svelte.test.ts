import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import PinPrompt from './PinPrompt.svelte';
import { vault } from '$lib/shell/vault.svelte';

let host: HTMLElement | null = null;
let component: Record<string, unknown> | null = null;

afterEach(() => {
	if (component) unmount(component);
	component = null;
	host?.remove();
	host = null;
	vi.restoreAllMocks();
});

function open(reason?: string): void {
	host = document.createElement('div');
	document.body.append(host);
	component = mount(PinPrompt, { target: host, props: { open: true, reason } }) as Record<
		string,
		unknown
	>;
	flushSync();
}

function pinBox(): HTMLInputElement {
	const box = document.querySelector('.pin-box input') as HTMLInputElement | null;
	if (!box) throw new Error('the prompt is not on screen');
	return box;
}

async function type(value: string): Promise<void> {
	const box = pinBox();
	box.value = value;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

async function press(): Promise<void> {
	const form = document.querySelector('form') as HTMLFormElement;
	form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
}

describe('the PIN prompt', () => {
	it('stays on screen and says so when the PIN is refused', async () => {
		vi.spyOn(vault, 'unlock').mockResolvedValue('wrong-pin');
		open();

		await type('0000');
		await press();

		expect(document.querySelector('.error')?.textContent).toContain('Incorrect PIN.');
		expect(
			document.querySelector('.pin-box input'),
			'the prompt closed on a refusal'
		).not.toBeNull();
	});

	it('says so when the tries run out, and still stays', async () => {
		vi.spyOn(vault, 'unlock').mockResolvedValue('too-many-attempts');
		open();

		await type('0000');
		await press();

		expect(document.querySelector('.error')?.textContent).toContain('Too many');
		expect(document.querySelector('.pin-box input')).not.toBeNull();
	});

	it('does not let Enter press Cancel', async () => {
		// quirk: jsdom does not press a form's first button when Enter is hit in a field
		open();

		const buttons = [...document.querySelectorAll('form button')];
		const cancel = buttons.find((one) => one.textContent?.trim() === 'Cancel');
		expect(cancel, 'the Cancel button is not inside the form any more').toBeDefined();
		expect((cancel as HTMLButtonElement).type).toBe('button');
	});

	it('closes only when the vault actually opens', async () => {
		vi.spyOn(vault, 'unlock').mockResolvedValue(null);
		open();

		await type('2468');
		await press();

		expect(document.querySelector('.pin-box input')).toBeNull();
	});
});

describe('what the prompt says it is for', () => {
	it('says its own reason when nothing is waiting on it', () => {
		open();
		expect(document.body.textContent).toContain('Unlock Hidden');
	});

	it("says the waiting act's words when one raised it", () => {
		open('Undo hiding');
		expect(document.body.textContent).toContain('Undo hiding');
		expect(document.body.textContent).not.toContain('Unlock Hidden');
	});
});
