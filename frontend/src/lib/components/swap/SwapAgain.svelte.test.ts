import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import SwapAgainStart from './SwapAgainStart.svelte';
import { AGAIN } from './samples';

/*
 * Swap again: the start from the last swap with one device, at once when its choices are
 * whole, else on Start's form, for that device only.
 */

/* Start's own form reads tunnels, folders and saved filters: answered empty here. */
vi.mock('$lib/api/client', async (real) => ({
	...(await real<typeof import('$lib/api/client')>()),
	api: { get: async () => [], post: async () => ({}) }
}));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	swapAgainOf: vi.fn(),
	startSwap: vi.fn()
}));

const { swapAgainOf, startSwap } = await import('./swap');
const again = vi.mocked(swapAgainOf);
const start = vi.mocked(startSwap);

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => vi.clearAllMocks());

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(component: typeof SwapAgainStart, props: object) {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(component, { target: host, props: props as never });
	await settle();
}

describe('Swap again with one device', () => {
	const person = [{ kind: 'person' as const, id: 'p' }];

	it('starts at once, for that device, when the last swap left whole choices', async () => {
		again.mockResolvedValue({
			...AGAIN,
			way: 'send',
			chosen: person,
			tunnel_id: 't',
			dest_folder_id: null
		});
		start.mockResolvedValue({
			session_id: 'S9',
			token: 'x',
			sentence: '',
			expires: 1,
			for_device: 'D1',
			for_name: null
		});
		const started: string[] = [];
		await draw(SwapAgainStart, {
			device: 'D1',
			onstarted: (one: { session_id: string }) => started.push(one.session_id)
		});
		expect(start).toHaveBeenCalledWith(person, 't', true, null, 'send', 'D1');
		expect(started).toEqual(['S9']);
	});

	it("opens Start on the last swap's way for the rest, saying who it is for", async () => {
		again.mockResolvedValue({ ...AGAIN, name: 'Hollis', way: 'receive' });
		await draw(SwapAgainStart, { device: 'D1', onstarted: () => undefined });
		expect(start).not.toHaveBeenCalled();
		const text = host.textContent ?? '';
		expect(text).toContain('Only Hollis can use this token.');
		expect(text).toContain('You still need to send a new token');
	});

	it('says why when it cannot', async () => {
		again.mockRejectedValue(new Error('down'));
		await draw(SwapAgainStart, { device: 'D1', onstarted: () => undefined });
		expect(host.textContent).toContain("The Swap couldn't start. Try again.");
	});
});
