/* In progress on the Swaps page: every swap that has not ended, as the server lists them. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import SwapsRunning, { RUNNING_WORDS } from './SwapsRunning.svelte';
import type { RunningSwap } from './swap';

const held = vi.hoisted(() => ({ goto: vi.fn(), read: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: held.goto }));
vi.mock('./swap', async (real) => ({
	...(await real<typeof import('./swap')>()),
	runningSwaps: held.read
}));

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.resetAllMocks();
});

const SWAP: RunningSwap = {
	session_id: 'S1',
	started_at: Math.floor(Date.now() / 1000),
	role: 'host',
	two_way: false,
	only: null,
	state: 'waiting',
	device: null,
	device_name: null,
	guest_name: null,
	rejoin_until: null,
	retry_at: null
};

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(...items: Partial<RunningSwap>[]): Promise<string[]> {
	held.read.mockResolvedValue({
		items: items.map((one, at) => ({ ...SWAP, session_id: `S${at + 1}`, ...one })),
		total: items.length
	});
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(SwapsRunning, { target: host });
	await settle();
	return [...host.querySelectorAll('.named')].map(
		(one) => one.textContent?.replace(/\s+/g, ' ').trim() ?? ''
	);
}

const button = (words: string) =>
	[...host.querySelectorAll('button')].find((one) => one.textContent?.trim() === words);

it('says so when nothing is in progress', async () => {
	await draw();
	expect(host.textContent).toContain(RUNNING_WORDS.none);
});

it('names a swap by its guest or its device, and says which way, since when and what it waits for', async () => {
	const rows = await draw(
		{},
		{ guest_name: 'sam' },
		{ role: 'guest', device: 'ABCDEFGH', device_name: 'Attic', state: 'transferring' },
		{ role: 'guest', device: 'ABCDEFGH' },
		{ two_way: true, state: 'connected', device: 'ABCDEFGH' }
	);
	expect(rows[0]).toBe(
		'A swap nobody has joined yet You send files. The swap began just now. Waiting for the other person to join with the token.'
	);
	expect(rows[1]).toBe(
		'sam You send files. The swap began just now. Waiting for sam to join with the token.'
	);
	expect(rows[2]).toMatch(
		/^Attic \(.*\) You receive files\. This Sift joined just now\. The files are/
	);
	/* The side that joined is told which way the files go only once it is connected. */
	expect(rows[3]).not.toMatch(/You (send|receive)/);
	expect(rows[4]).toContain('You each send files.');
});

it('says a lost connection, and until when only for how long the swap can be joined again', async () => {
	const rows = await draw(
		{ role: 'guest', state: 'cut_off', device: 'A', retry_at: 5, rejoin_until: 9 },
		{ role: 'guest', state: 'cut_off', device: 'A' },
		{ role: 'host', state: 'cut_off', device: 'A', rejoin_until: 9 }
	);
	expect(rows[0]).toContain('Sift is trying to reach the other person again.');
	expect(rows[0]).not.toContain('until');
	expect(rows[2]).toContain('The other person can rejoin until');
	expect(rows[1]).toContain(
		'Sift is still trying, and you can open the swap to paste a new token.'
	);
	expect(rows[1]).not.toContain('is trying');
});

it('opens any of them, whichever browser it was opened in', async () => {
	localStorage.clear();
	await draw({ session_id: 'ELSEWHERE' });
	button(RUNNING_WORDS.open)?.click();
	expect(held.goto).toHaveBeenCalledWith('/swap?session=ELSEWHERE');
});

it('says the list could not be read, and reads it again on a press', async () => {
	held.read.mockRejectedValueOnce(new Error('offline'));
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(SwapsRunning, { target: host });
	await settle();
	expect(host.textContent).toContain(RUNNING_WORDS.cannotLoad);
	expect(host.textContent).not.toContain(RUNNING_WORDS.none);
	held.read.mockResolvedValue({ items: [], total: 0 });
	button(RUNNING_WORDS.again)?.click();
	await settle();
	expect(host.textContent).toContain(RUNNING_WORDS.none);
});
