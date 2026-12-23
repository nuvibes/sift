/* Turning network sharing on and off: what is said while Sift restarts, and what it says happened. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { Sharing } from '$lib/bridge';
import NetworkSharing from './NetworkSharing.svelte';

const mocks = vi.hoisted(() => ({
	sharing: vi.fn(),
	setSharing: vi.fn(),
	firewall: vi.fn(),
	load: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { load: mocks.load } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/bridge', async (original) => {
	const real = await original<typeof import('$lib/bridge')>();
	return {
		...real,
		bridge: {
			...real.bridge,
			canShareOnNetwork: () => true,
			sharing: mocks.sharing,
			setSharing: mocks.setSharing,
			firewall: mocks.firewall
		}
	};
});

const state = (on: boolean, over: Partial<Sharing> = {}): Sharing => ({
	mode: 'standalone',
	enabled: on,
	live: on,
	address: on ? 'http://192.0.2.4:5171' : null,
	port: 5171,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 8; round += 1) await tick();
	flushSync();
}

async function draw(shared: Sharing) {
	mocks.sharing.mockResolvedValue(shared);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(NetworkSharing, { target: host });
	await settle();
}

const toggle = () => host.querySelector<HTMLElement>('[role="switch"]')!;
const sheet = () => document.querySelector('[role="dialog"]');
const said = () => host.textContent?.replace(/\s+/g, ' ') ?? '';

beforeEach(() => {
	mocks.firewall.mockResolvedValue({ state: 'open', networks: ['Private'], scope: 'private' });
	mocks.load.mockResolvedValue(undefined);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it.each([
	[
		'on',
		true,
		'Sharing this library with other devices on your network\u2026',
		'Other devices on your network can now open this library'
	],
	[
		'off',
		false,
		'Stopping sharing, so only the computer running Sift can reach this library\u2026',
		'This library is no longer shared'
	]
])(
	'says it is turning sharing %s until Sift is back, then that it did',
	async (_way, on, meanwhile, done) => {
		let answer = (_state: Sharing) => {};
		mocks.setSharing.mockReturnValue(new Promise<Sharing>((resolve) => (answer = resolve)));
		await draw(state(!on));

		toggle().click();
		await settle();
		expect(mocks.setSharing).toHaveBeenCalledExactlyOnceWith(on);
		expect(sheet()?.textContent).toContain(meanwhile);
		expect(said()).toContain('Restarting Sift to change network sharing.');
		expect(mocks.show).not.toHaveBeenCalled();
		expect(mocks.load).not.toHaveBeenCalled();

		answer(state(on));
		await settle();
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(done, { tone: 'success' });
		expect(mocks.load).toHaveBeenCalledOnce();
		expect(toggle().getAttribute('aria-checked')).toBe(String(on));
		expect(said()).not.toContain('Restarting Sift');
	}
);

it('goes on with the change when Escape is pressed while Sift restarts', async () => {
	let answer = (_state: Sharing) => {};
	mocks.setSharing.mockReturnValue(new Promise<Sharing>((resolve) => (answer = resolve)));
	await draw(state(false));
	toggle().click();
	await settle();

	sheet()?.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
	);
	await settle();
	expect(said()).toContain('Restarting Sift to change network sharing.');

	answer(state(true));
	await settle();
	expect(mocks.setSharing).toHaveBeenCalledExactlyOnceWith(true);
	expect(toggle().getAttribute('aria-checked')).toBe('true');
	expect(mocks.load).toHaveBeenCalledOnce();
});

it('asks Windows about the port once sharing is on, and says what it lets through', async () => {
	mocks.setSharing.mockResolvedValue(state(true));
	await draw(state(false));
	expect(mocks.firewall).not.toHaveBeenCalled();

	toggle().click();
	await settle();

	expect(mocks.firewall).toHaveBeenCalledOnce();
	expect(said()).toContain('Windows lets your other devices reach Sift on port 5171.');
});

it("says who can reach the library hasn't changed when Sift could not restart", async () => {
	mocks.setSharing.mockResolvedValue(state(true, { live: false }));
	await draw(state(false));

	toggle().click();
	await settle();

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
		"Couldn't change sharing. Who can reach this library hasn't changed.",
		{ tone: 'error' }
	);
	expect(said()).toContain('nothing is shared yet');
});

it('says the address could not be found while sharing is on without one', async () => {
	await draw(state(true, { address: null }));

	expect(said()).toContain("Sift couldn't find the address of the computer running Sift.");
	expect([...host.querySelectorAll('button')].map((one) => one.textContent)).not.toContain('Copy');
});
