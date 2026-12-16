/* The one dialog that takes the password again, for whatever request is waiting on it. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const asked = vi.hoisted(() => ({ ask: null as (() => Promise<boolean>) | null }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post: vi.fn() },
	onPasswordAsked: (ask: (() => Promise<boolean>) | null) => (asked.ask = ask)
}));

import AskAgain, { ASK_AGAIN } from './AskAgain.svelte';
import { api, ApiError } from '$lib/api/client';
import { askAgain } from '$lib/shell/ask-again.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(AskAgain, { target: host }) as Record<string, unknown>;
	flushSync();
}

afterEach(() => {
	askAgain.settle(false);
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.clearAllMocks();
});

function dialog(): HTMLElement {
	return document.querySelector('[role="alertdialog"], [role="dialog"]') as HTMLElement;
}

function typeAndSend(password: string) {
	const box = dialog().querySelector('input') as HTMLInputElement;
	box.value = password;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	dialog()
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
}

describe('the password asked again', () => {
	it('is the client asker while mounted, and not after', () => {
		draw();
		expect(asked.ask).not.toBeNull();
		unmount(drawn!);
		drawn = null;
		expect(asked.ask).toBeNull();
	});

	it('says why, stays open on a wrong password, and answers yes once accepted', async () => {
		draw();
		const given = asked.ask!();
		await vi.waitFor(() => {
			flushSync();
			expect(dialog()?.textContent).toContain(ASK_AGAIN.why);
		});
		expect(dialog().textContent).toContain(ASK_AGAIN.title);

		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(401, 'no'));
		typeAndSend('not it');
		await vi.waitFor(() => {
			flushSync();
			expect(dialog().textContent).toContain(ASK_AGAIN.wrong);
		});

		vi.mocked(api.post).mockResolvedValueOnce(undefined);
		typeAndSend('the password');
		await expect(given).resolves.toBe(true);
		expect(api.post).toHaveBeenLastCalledWith('/auth/again', {
			body: { password: 'the password' }
		});
	});

	it('answers no when closed', async () => {
		draw();
		const given = asked.ask!();
		await vi.waitFor(() => {
			flushSync();
			expect(dialog()).not.toBeNull();
		});
		askAgain.settle(false);
		await expect(given).resolves.toBe(false);
	});

	it('says a failure that is not the password as one', async () => {
		draw();
		void asked.ask!();
		await vi.waitFor(() => {
			flushSync();
			expect(dialog()).not.toBeNull();
		});
		vi.mocked(api.post).mockRejectedValueOnce(new Error('down'));
		typeAndSend('the password');
		await vi.waitFor(() => {
			flushSync();
			expect(dialog().textContent).toContain(ASK_AGAIN.failed);
		});
	});
});
