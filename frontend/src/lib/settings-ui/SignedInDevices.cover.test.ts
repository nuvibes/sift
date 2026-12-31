import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import SignedInDevices from './SignedInDevices.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

const NOW = Math.floor(Date.now() / 1000);
const show = vi.fn<typeof toasts.show>();

beforeEach(() => {
	show.mockReset().mockReturnValue(1);
	vi.spyOn(toasts, 'show').mockImplementation(show);
});

function draw(): void {
	drawn = mount(SignedInDevices, { target: document.body }) as Record<string, unknown>;
}

it('says a device could not be signed out, and lists it still with its press back', async () => {
	const phone = { id: 'a/b', kind: 'phone', since: NOW - 60, last_seen: NOW, current: false };
	const get = vi.spyOn(api, 'get').mockResolvedValue([phone] as never);
	const del = vi.spyOn(api, 'del').mockRejectedValue(new Error('no answer'));
	draw();
	const press = () => document.querySelector<HTMLButtonElement>('button[aria-label^="Sign out"]');
	(await until(press)).click();

	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith("Sift couldn't sign out that device", {
			tone: 'error',
			failure: expect.anything()
		})
	);
	expect(del).toHaveBeenCalledExactlyOnceWith('/auth/sessions/a%2Fb');
	await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2));
	expect((await until(press)).disabled).toBe(false);
});

it('says the devices could not be loaded', async () => {
	vi.spyOn(api, 'get').mockRejectedValue(new Error('no answer'));
	draw();

	await until(() => document.body.textContent?.includes("Sift couldn't load these devices."));
	expect(document.querySelector('button[aria-label^="Sign out"]')).toBeNull();
});
