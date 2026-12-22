/* The swap page and the jobs bell: a running swap is read again on each ring, and one that is over
 * is not, nor is its receipt, which stays drawn. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import Page from './+page.svelte';
import { jobChanges } from '$lib/library/changes.svelte';
import { GUEST_RECEIPT, SESSION } from '$lib/components/swap/samples';
import type { SwapSession } from '$lib/components/swap/swap';
import { openedSwaps } from '$lib/swap/opened';

const api = vi.hoisted(() => ({ readSession: vi.fn(), readReceipt: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$app/state', () => ({
	page: { state: {}, url: new URL('http://sift.local/swap?session=S1') }
}));
vi.mock('$lib/components/swap/swap', async (real) => ({
	...(await real<typeof import('$lib/components/swap/swap')>()),
	readSession: (id: string) => api.readSession(id)
}));
vi.mock('$lib/components/swap/receipt', async (real) => ({
	...(await real<typeof import('$lib/components/swap/receipt')>()),
	readReceipt: (id: string) => api.readReceipt(id)
}));

const RINGS = 5;

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.clearAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 5; turn++) {
		await tick();
		await Promise.resolve();
	}
	flushSync();
}

async function drawn(session: SwapSession): Promise<void> {
	api.readSession.mockResolvedValue(session);
	api.readReceipt.mockResolvedValue({ ...GUEST_RECEIPT, session_id: session.id });
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(Page, { target: host });
	await settle();
}

async function ring(): Promise<void> {
	jobChanges.changed();
	await settle();
}

describe('the swap page on a jobs bell', () => {
	it('reads neither an ended swap nor its receipt again, and the receipt stays drawn', async () => {
		await drawn({ ...SESSION, state: 'ended', end_reason: 'ended by you', ended_at: 2 });
		expect(host.textContent).toContain('Undo this swap');
		expect([api.readSession.mock.calls.length, api.readReceipt.mock.calls.length]).toEqual([1, 1]);
		for (let rung = 0; rung < RINGS; rung++) {
			await ring();
			expect(host.querySelector('.bone')).toBeNull();
			expect(host.textContent).toContain('Undo this swap');
		}
		expect([api.readSession.mock.calls.length, api.readReceipt.mock.calls.length]).toEqual([1, 1]);
	});

	it('reads a running swap again on each ring', async () => {
		await drawn({ ...SESSION, state: 'connected' });
		expect(api.readSession).toHaveBeenCalledTimes(1);
		for (let rung = 0; rung < RINGS; rung++) await ring();
		expect(api.readSession).toHaveBeenCalledTimes(1 + RINGS);
		expect(api.readReceipt).not.toHaveBeenCalled();
	});

	it('keeps a way back to a running swap, and none to one that has ended', async () => {
		localStorage.clear();
		await drawn({ ...SESSION, state: 'ended', end_reason: 'ended by you', ended_at: 2 });
		expect(openedSwaps()).toEqual([]);
		unmount(shown!);
		shown = undefined;
		await drawn({ ...SESSION, state: 'connected' });
		expect(openedSwaps()).toEqual([SESSION.id]);
	});
});
