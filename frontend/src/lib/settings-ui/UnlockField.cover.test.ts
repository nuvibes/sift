/* The password field that unlocks the saved keys, as a settings row and on one line: what it sends,
 * what a wrong password leaves, and when it can be pressed. */

import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { REFUSED, unlock } from '$lib/shell/unlock.svelte';
import { GREYED } from '$lib/tips/greyed';
import UnlockField from './UnlockField.svelte';

const onunlocked = vi.fn();
let send: MockInstance<(typeof unlock)['unlock']>;
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw(layout: 'row' | 'inline', focus = false) {
	drawn = mount(UnlockField, { target: host, props: { layout, focus, onunlocked } });
	flushSync();
}

const box = () => host.querySelector('input')!;
const button = () => host.querySelector<HTMLButtonElement>('button[type="submit"]')!;
const alert = () => host.querySelector('[role="alert"]')?.textContent?.trim();

function type(password: string) {
	box().value = password;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function submit() {
	const event = new SubmitEvent('submit', { bubbles: true, cancelable: true });
	host.querySelector('form')?.dispatchEvent(event);
	flushSync();
	return event;
}

async function settle() {
	for (let round = 0; round < 6; round += 1) await tick();
	flushSync();
}

beforeEach(() => {
	send = vi.spyOn(unlock, 'unlock');
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.restoreAllMocks();
	onunlocked.mockReset();
	document.body.innerHTML = '';
});

describe.each(['row', 'inline'] as const)('drawn as %s', (layout) => {
	it('has a named box, and waits for a password before it can be pressed', () => {
		draw(layout);

		expect(host.querySelector(`label[for="${box().id}"]`)?.textContent).toContain('Your password');
		expect(box().type).toBe('password');
		expect(button().disabled).toBe(true);
		type('correct horse');
		expect(button().disabled).toBe(false);
	});

	it('sends the password once, and is emptied once the keys are unlocked', async () => {
		let answer = (_unlocked: boolean) => {};
		send.mockReturnValue(new Promise<boolean>((resolve) => (answer = resolve)));
		draw(layout);
		type('correct horse');

		expect(submit().defaultPrevented).toBe(true);
		expect(send).toHaveBeenCalledExactlyOnceWith('correct horse');
		expect(button().disabled).toBe(true);
		expect(onunlocked).not.toHaveBeenCalled();
		answer(true);
		await settle();

		expect(onunlocked).toHaveBeenCalledOnce();
		expect(box().value).toBe('');
		expect(alert()).toBeUndefined();
	});

	it('says a password did not work, and keeps it to be corrected', async () => {
		send.mockResolvedValue(false);
		draw(layout);
		type('wrong horse');

		submit();
		await settle();

		expect(host.textContent).toContain(REFUSED);
		expect(box().getAttribute('aria-invalid')).toBe('true');
		expect(document.getElementById(box().getAttribute('aria-describedby') ?? '')?.textContent).toBe(
			REFUSED
		);
		expect(box().value).toBe('wrong horse');
		expect(button().disabled).toBe(false);
		expect(onunlocked).not.toHaveBeenCalled();
	});

	it('sends nothing for an empty box', () => {
		draw(layout);

		submit();

		expect(send).not.toHaveBeenCalled();
	});

	it('says what it waits for when the pointer rests on the greyed press', async () => {
		draw(layout);

		button().dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

		await vi.waitFor(() => {
			flushSync();
			const hint = document.querySelector('[role="tooltip"]');
			expect(hint?.querySelector('.heading')?.textContent).toBe('Unlock');
			expect(hint?.textContent).toContain(GREYED.noPassword);
		});
	});
});

it('takes the typing at once where a press asked for it', () => {
	draw('inline', true);

	expect(document.activeElement).toBe(box());
});
