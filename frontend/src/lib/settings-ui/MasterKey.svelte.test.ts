/* The key for saved cookies, keys and tunnels, changed for a new one with the password. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

import MasterKey from './MasterKey.svelte';
import { api, ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { KEY } from './Privacy.search';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(MasterKey, { target: host }) as Record<string, unknown>;
	flushSync();
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.clearAllMocks();
});

function type(value: string) {
	const box = host.querySelector<HTMLInputElement>('input')!;
	box.value = value;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function submit() {
	host
		.querySelector('form')!
		.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
}

async function settled(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

describe('the key for saved cookies, keys and tunnels', () => {
	it('says what the press does, and sends nothing without a password', () => {
		draw();
		expect(host.textContent).toContain(KEY.name);
		expect(host.textContent).toContain(KEY.help);
		submit();
		expect(api.post).not.toHaveBeenCalled();
	});

	it('changes the key with the password, says so, and empties the field', async () => {
		draw();
		vi.mocked(api.post).mockResolvedValueOnce({ sealed: 3, unreadable: 0 });
		type('my password');
		submit();
		await settled(() => expect(toasts.show).toHaveBeenCalledWith(KEY.done, { tone: 'success' }));
		expect(api.post).toHaveBeenCalledWith('/auth/master-key', {
			body: { password: 'my password' }
		});
		expect(host.querySelector<HTMLInputElement>('input')!.value).toBe('');
	});

	it('says a wrong password is wrong, what the server refused, and a failure with no words', async () => {
		draw();
		vi.mocked(api.post).mockRejectedValueOnce(new ApiError(401, 'password is incorrect'));
		type('not it');
		submit();
		await settled(() => expect(host.textContent).toContain(KEY.wrong));

		vi.mocked(api.post).mockRejectedValueOnce(
			new ApiError(
				403,
				'Forbidden',
				'You can only do this from the same network as the computer running Sift.'
			)
		);
		submit();
		await settled(() =>
			expect(host.textContent).toContain(
				'You can only do this from the same network as the computer running Sift.'
			)
		);

		vi.mocked(api.post).mockRejectedValueOnce(new Error('offline'));
		submit();
		await settled(() => expect(host.textContent).toContain(KEY.failed));
		expect(toasts.show).not.toHaveBeenCalled();
	});
});
