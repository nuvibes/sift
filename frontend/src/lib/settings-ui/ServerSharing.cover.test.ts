/* Turning sharing on at the computer running Sift, and a request that never reached it. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ set: vi.fn(), follow: vi.fn() }));

vi.mock('$lib/desktop/server-shell', () => ({ setServerSharing: mocks.set }));
vi.mock('$lib/shell/health', () => ({ serverBootId: async () => 'run-1' }));
vi.mock('./follow-switch', () => ({ followSwitch: mocks.follow }));

import ServerSharing from './ServerSharing.svelte';
import { ApiError } from '$lib/api/client';
import { COPY } from './General.search';

const WORDS = COPY.server.sharing;
const arrive = () => {};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.set.mockResolvedValue({ ok: true, refusal: null });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function turnOn(): Promise<void> {
	drawn = mount(ServerSharing, {
		target: host,
		props: {
			machine: 'DESK-ONE',
			sharing: { enabled: false, live: false, address: null, port: 5171 },
			arrive
		}
	});
	await settle();
	control()?.click();
	await settle();
}

const control = () => host.querySelector<HTMLButtonElement>('[role="switch"]');
const checked = () => control()?.getAttribute('aria-checked');

it('turns sharing on without asking, says Sift is restarting there, and waits for it', async () => {
	let back: (came: boolean) => void = () => {};
	mocks.follow.mockReturnValue(new Promise((resolve) => (back = resolve)));
	await turnOn();

	expect(document.body.querySelector('[role="alertdialog"]')).toBeNull();
	expect(mocks.set).toHaveBeenCalledExactlyOnceWith(true);
	expect(mocks.follow).toHaveBeenCalledExactlyOnceWith('run-1', { arrive });
	expect(host.textContent).toContain(WORDS.restarting('DESK-ONE'));
	expect(checked()).toBe('true');

	back(true);
	await settle();
	expect(host.textContent).not.toContain(COPY.server.slow);
});

it('says so when Sift has not come back in time', async () => {
	mocks.follow.mockResolvedValue(false);
	await turnOn();
	expect(host.textContent).toContain(COPY.server.slow);
});

it.each([
	[
		"the server's own reason",
		new ApiError(403, 'Forbidden', 'Only an admin can.'),
		'Only an admin can.'
	],
	['that the request did not arrive', new Error('offline'), WORDS.cannot]
])('says %s and puts the switch back when the request fails', async (_said, error, words) => {
	mocks.set.mockRejectedValue(error);
	await turnOn();
	expect(host.textContent).toContain(words);
	expect(checked()).toBe('false');
	expect(mocks.follow).not.toHaveBeenCalled();
	expect(host.textContent).not.toContain(WORDS.restarting('DESK-ONE'));
});
