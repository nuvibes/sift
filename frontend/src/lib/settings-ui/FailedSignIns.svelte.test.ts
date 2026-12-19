/* Failed sign-ins: how many, how many from outside, and a caution only where the password was right. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn() }
}));

import FailedSignIns from './FailedSignIns.svelte';
import { api } from '$lib/api/client';
import { FAILED } from './Privacy.search';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.clearAllMocks();
});

async function draw(answer: Promise<unknown>, until: string) {
	vi.mocked(api.get).mockReturnValue(answer as never);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FailedSignIns, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain(until);
	});
}

describe('failed sign-ins', () => {
	it('says none, with no caution', async () => {
		await draw(Promise.resolve({ tries: 0, outside: 0, password_right: 0, last_at: null }), 'None');
		expect(host.textContent).toContain(FAILED.help);
		expect(host.querySelector('.caution')).toBeNull();
	});

	it('counts those from outside, and cautions where the password was right', async () => {
		const last_at = Math.floor(Date.now() / 1000) - 3 * 3600;
		await draw(Promise.resolve({ tries: 12, outside: 9, password_right: 1, last_at }), '12');
		// The control column holds the bare count; where they came from is said under the row.
		expect(host.querySelector('.fact')?.textContent?.trim()).toBe('12');
		expect(host.textContent).toContain('9 came from outside your network.');
		expect(host.textContent).not.toContain('12, 9 from outside');
		expect(host.textContent).toContain('3 hours ago');
		expect(host.querySelector('.caution')?.textContent).toContain(FAILED.passwordKnown(1));
	});

	it('says when they could not be read', async () => {
		await draw(Promise.reject(new Error('gone')), FAILED.unread);
	});
});
