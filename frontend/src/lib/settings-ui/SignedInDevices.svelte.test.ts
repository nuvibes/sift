/* Where you're signed in: this device named, every other one with a Sign out. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), del: vi.fn(async () => undefined) }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

import SignedInDevices from './SignedInDevices.svelte';
import { api } from '$lib/api/client';
import { DEVICES } from './Profile.search';

const NOW = Math.floor(Date.now() / 1000);
const DEVICES_NOW = [
	{ id: 's1', kind: 'computer', since: NOW - 3600, last_seen: NOW, current: true },
	{
		id: 's2',
		kind: 'phone',
		since: NOW - 86400,
		last_seen: NOW - 600,
		current: false,
		outside: true
	},
	{ id: 's3', kind: 'something new', since: NOW - 60, last_seen: NOW - 60, current: false },
	{
		id: 's4',
		kind: 'computer',
		name: 'Firefox on Linux',
		since: NOW - 60,
		last_seen: NOW - 60,
		current: false
	}
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.clearAllMocks();
});

async function draw() {
	vi.mocked(api.get).mockResolvedValue(DEVICES_NOW);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(SignedInDevices, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => {
		flushSync();
		expect(host.textContent).toContain('Phone');
	});
}

describe('where you are signed in', () => {
	it('names each device by its kind, this one without a Sign out', async () => {
		await draw();
		expect(host.textContent).toContain(DEVICES.here);
		expect(host.textContent).toContain('Computer');
		expect(host.textContent).toContain(DEVICES.kinds.unknown);
		expect(host.querySelectorAll('button')).toHaveLength(3);
	});

	it('names a device by what its browser said, where it said', async () => {
		await draw();
		expect(host.textContent).toContain('Firefox on Linux');
		const labels = [...host.querySelectorAll('button')].map((b) => b.getAttribute('aria-label'));
		expect(labels).toContain('Sign out Firefox on Linux');
	});

	it('says which devices signed in from outside your network, and only those', async () => {
		await draw();
		// Once: the phone alone signed in from outside.
		expect(host.textContent?.split(DEVICES.outside)).toHaveLength(2);
	});

	it('signs another device out and reads the list again', async () => {
		await draw();
		const press = [...host.querySelectorAll('button')].find((b) =>
			b.getAttribute('aria-label')?.includes('phone')
		)!;
		press.click();
		await vi.waitFor(() => expect(api.del).toHaveBeenCalledWith('/auth/sessions/s2'));
		await vi.waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
	});
});

describe('a long list', () => {
	it('shows this device and the ones used last, five at first and five more a press', async () => {
		const many = Array.from({ length: 8 }, (_, n) => ({
			id: `m${n}`,
			kind: 'phone',
			name: `Phone ${n}`,
			since: NOW - 86400,
			last_seen: NOW - n * 60,
			current: false
		}));
		// The server's order is not the screen's: this device comes last here.
		const answer = [...many, { ...DEVICES_NOW[0], last_seen: NOW - 9999 }];
		vi.mocked(api.get).mockResolvedValue(answer);
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(SignedInDevices, { target: host }) as Record<string, unknown>;
		await vi.waitFor(() => {
			flushSync();
			expect(host.textContent).toContain('Phone 0');
		});

		const signOuts = () =>
			[...host.querySelectorAll('button')].filter((one) => one.textContent?.includes('Sign out'));
		// This device (no Sign out) and the four used last; the press says what it adds.
		expect(signOuts()).toHaveLength(4);
		const text = host.textContent ?? '';
		expect(text.indexOf(DEVICES.here)).toBeLessThan(text.indexOf('Phone 0'));
		expect(text).toContain('Phone 3');
		expect(text).not.toContain('Phone 4');
		expect(text).not.toContain('Show all');
		const more = [...host.querySelectorAll('button')].find((one) =>
			one.textContent?.includes('more')
		)!;
		expect(more.textContent?.trim()).toBe('Show 4 more');
		more.click();
		flushSync();
		expect(signOuts()).toHaveLength(8);
		expect(host.textContent).toContain('9 of 9 devices');
	});
});
