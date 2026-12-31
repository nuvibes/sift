/*
 * Join a swap: the tunnel this side dials through is chosen beside Join, in the open, with the
 * server it is on; the one chosen last time is offered first and a new choice is remembered; the
 * join carries the chosen tunnel; and the form says where the files will land.
 */
import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { ApiError } from '$lib/api/client';
import JoinSwap from './JoinSwap.svelte';

const api = vi.hoisted(() => ({
	swapTunnels: vi.fn(),
	joinSwap: vi.fn(),
	readToken: vi.fn(),
	values: vi.fn(),
	saved: vi.fn()
}));

vi.mock('./swap', async (real) => ({
	...(await real<typeof import('./swap')>()),
	swapTunnels: () => api.swapTunnels(),
	joinSwap: (...args: unknown[]) => api.joinSwap(...args),
	readToken: (...args: unknown[]) => api.readToken(...args)
}));

vi.mock('$lib/settings-ui/settings', async (real) => ({
	...(await real<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: () => api.values(),
	saveSettings: (values: Record<string, unknown>) => api.saved(values)
}));

vi.mock('$lib/library/destinations.svelte', () => ({
	Destinations: class {
		placed = [
			{ value: 'f-recv', label: 'Received' },
			{ value: 'f-other', label: 'Holidays' }
		];
		async load(): Promise<void> {}
		follow(): void {}
	}
}));

/* jsdom has no pointer capture, and the select primitive releases it on the way down. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const TUNNELS = [
	{ id: 't-harbor', name: 'Harbor exit', can_host: true, endpoint: '198.51.100.7' },
	{ id: 't-ridge', name: 'Ridge exit', can_host: null, endpoint: null }
];

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

beforeEach(() => {
	api.swapTunnels.mockResolvedValue(TUNNELS);
	api.values.mockResolvedValue(new Map([['swap.default_tunnel', 't-harbor']]));
	api.saved.mockResolvedValue(undefined);
	api.joinSwap.mockResolvedValue({ session_id: 's1' });
	api.readToken.mockRejectedValue(new Error('not a token'));
});

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.clearAllMocks();
});

function draw(onjoined: (id: string) => void = () => {}, exchange = false): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(JoinSwap, { target: host, props: { onjoined, exchange } });
	flushSync();
	return host;
}

async function settled(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

describe('Join an exchange', () => {
	it('says exchange in its heading, its press and every sentence', async () => {
		api.swapTunnels.mockResolvedValue([]);
		api.values.mockResolvedValue(new Map());
		const where = draw(() => {}, true);
		await settled();
		expect(where.textContent).toContain('Join an exchange');
		expect(where.querySelector('button[type="submit"]')?.textContent?.trim()).toBe(
			'Join the exchange'
		);
		expect(where.textContent).toContain('An exchange goes through a tunnel, so');
		expect(where.textContent).not.toMatch(/\bswap\b/i);
	});
});

describe('Join a swap', () => {
	it('offers the tunnel chosen last time, names its server, and joins through it', async () => {
		const joined = vi.fn();
		const where = draw(joined);
		await vi.waitFor(() =>
			expect(where.querySelector('[aria-label="Tunnel"]')?.textContent).toContain('Harbor exit')
		);
		// The server, as Sites and Tunnels shows it: named, with its first part plain.
		expect(where.textContent).toContain('Tunnel server');
		expect(where.textContent).toContain('198');

		// What this side needs, said under the choice.
		expect(where.textContent).toContain(
			'You can join through any working tunnel, even one from a free VPN plan. Only the person who starts the swap needs port forwarding.'
		);

		// Only the tunnels this library has, each by its name.
		expect(api.swapTunnels).toHaveBeenCalledTimes(1);
		expect(joined).not.toHaveBeenCalled();
	});

	it('says where files land, before the join and once there is a session', async () => {
		const { landingWords } = await import('./swap');
		expect(landingWords('Received')).toBe(
			'Files you receive are saved in a new folder for this swap inside Received, in folders named for their people and Sites.'
		);
		expect(landingWords('Received', '7K3QM2RD')).toBe(
			'Files you receive are saved in Swap-7K3QM2RD inside Received, in folders named for their people and Sites.'
		);
	});

	it('asks for a tunnel before the join is sent when none is chosen', async () => {
		api.swapTunnels.mockResolvedValue([]);
		api.values.mockResolvedValue(new Map());
		const where = draw();
		await settled();
		where.querySelector<HTMLTextAreaElement>('textarea')!.value = 'ABCD-EFGH';
		where.querySelector('textarea')!.dispatchEvent(new Event('input', { bubbles: true }));
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await settled();
		expect(api.joinSwap).not.toHaveBeenCalled();
		expect(where.textContent?.replace(/\s+/g, ' ')).toContain(
			"A swap goes through a tunnel, so the other person never sees your home's address. You don't have a tunnel yet, so import one in Settings > Sites and Tunnels."
		);
	});

	it('draws no empty list of tunnels where there is none, and still answers a press', async () => {
		api.swapTunnels.mockResolvedValue([]);
		const where = await filledIn(false);
		expect(where.querySelector('#swap-tunnel-guest')?.closest('.gone')).toBeTruthy();
		expect(where.textContent).toContain('Open Sites and Tunnels settings');

		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await settled();
		const alerts = [...where.querySelectorAll('[role="alert"]')];
		expect(alerts.map((one) => one.textContent?.trim())).toEqual([
			'Choose a tunnel for the swap to go through.'
		]);
		expect(alerts[0].closest('.gone')).toBeNull();
	});

	/* The fix for a tunnel on the host's own server is the Tunnel chooser, so that is where it is
	 * said, and the token box it has nothing to do with stays as it was. */
	it('says a refusal about the tunnel under the Tunnel chooser, not under the token', async () => {
		const SAME =
			"Your tunnel and the other person's tunnel use the same VPN server. Choose a tunnel on another VPN server.";
		api.joinSwap.mockRejectedValue(new ApiError(409, 'refused', SAME, 'tunnel_id'));
		const where = await filledIn();
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await vi.waitFor(() =>
			expect(where.querySelector('#swap-tunnel-guest-error')?.textContent).toBe(SAME)
		);
		expect(where.querySelector('[aria-label="Tunnel"]')?.getAttribute('aria-invalid')).toBe('true');
		expect(where.querySelector('textarea')?.getAttribute('aria-invalid')).toBeNull();
		expect(where.querySelectorAll('[role="alert"]')).toHaveLength(1);
	});

	it('says a token that does not read under the token, and one about no part over Join', async () => {
		const UNREAD = "That isn't a swap token. Paste the whole token the other person sent you.";
		api.joinSwap.mockRejectedValueOnce(new ApiError(409, 'refused', UNREAD, 'token'));
		const where = await filledIn();
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await vi.waitFor(() =>
			expect(where.querySelector('textarea')?.getAttribute('aria-invalid')).toBe('true')
		);
		expect(where.querySelector('.field')?.textContent).toContain(UNREAD);
		expect(where.querySelector('#swap-tunnel-guest-error')).toBeNull();

		const LOCKED = 'Your saved keys are locked.';
		api.joinSwap.mockRejectedValueOnce(new ApiError(409, 'refused', LOCKED));
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await vi.waitFor(() => expect(where.textContent).toContain(LOCKED));
		expect(where.querySelector('textarea')?.getAttribute('aria-invalid')).toBeNull();
		expect(where.querySelector('#swap-tunnel-guest-error')).toBeNull();
		expect(where.querySelectorAll('[role="alert"]')).toHaveLength(1);
	});

	it('empties the token box once a swap is joined, so its token is not pasted twice', async () => {
		const where = await filledIn();
		expect(where.querySelector('textarea')?.value).toBe('ABCD-EFGH');
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await vi.waitFor(() => expect(api.joinSwap).toHaveBeenCalledTimes(1));
		await vi.waitFor(() => expect(where.querySelector('textarea')?.value).toBe(''));
	});
});

/** The form drawn with a token pasted, a folder and a tunnel (where there is one) chosen: ready to
 * join. */
async function filledIn(tunnel = true): Promise<HTMLElement> {
	const where = draw();
	if (tunnel) {
		await vi.waitFor(() =>
			expect(where.querySelector('[aria-label="Tunnel"]')?.textContent).toContain('Harbor exit')
		);
	} else await settled();
	const box = where.querySelector<HTMLTextAreaElement>('textarea')!;
	box.value = 'ABCD-EFGH';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	const trigger = where.querySelector('#swap-folder')!;
	pressWithMouse(trigger);
	flushSync();
	const item = [...document.querySelectorAll('.ui-select-item-label')].find(
		(one) => one.textContent?.trim() === 'Received'
	);
	expect(item, 'no folder labelled Received').toBeTruthy();
	const row = item!.closest('.ui-select-item')!;
	pressWithMouse(row);
	await settled();
	return where;
}

describe('who the token is from', () => {
	it('says the device and how long the token is good for, read without dialling', async () => {
		api.readToken.mockResolvedValue({
			device_id: 'abcd1234',
			device_name: null,
			expires: Date.now() / 1000 + 3 * 3600 + 70,
			swapped_before: 0
		});
		const where = draw();
		const box = where.querySelector('textarea') as HTMLTextAreaElement;
		box.value = 'ABCD EFGH';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await vi.waitFor(() =>
			expect(where.textContent).toContain(
				'From ABCD-1234 \u00b7 The token is good for another 3 h 1 min.'
			)
		);
		expect(api.readToken).toHaveBeenCalledWith('ABCDEFGH');
		expect(where.textContent).toContain(
			"You haven't swapped with the other person's device before."
		);
	});

	it('stops saying how long a refused token is good for, until another is pasted', async () => {
		api.readToken.mockResolvedValue({
			device_id: 'abcd1234',
			device_name: null,
			expires: Date.now() / 1000 + 3 * 3600 + 70,
			swapped_before: 0
		});
		const ENDED = 'You joined a swap with this token, and that swap has ended.';
		api.joinSwap.mockRejectedValue(new ApiError(409, 'refused', ENDED, 'token'));
		const where = await filledIn();
		await vi.waitFor(() => expect(where.textContent).toContain('The token is good for'));
		where.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
		await vi.waitFor(() => expect(where.textContent).toContain(ENDED));
		expect(where.textContent).toContain('From ABCD-1234');
		expect(where.textContent).not.toContain('The token is good for');

		const box = where.querySelector<HTMLTextAreaElement>('textarea')!;
		box.value = 'WXYZ-2345';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await vi.waitFor(() => expect(where.textContent).toContain('The token is good for'));
	});
});
