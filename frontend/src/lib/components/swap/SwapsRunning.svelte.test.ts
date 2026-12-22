/* In progress on the Swaps page: a way back to each swap opened here that has not ended. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { ApiError } from '$lib/api/client';
import { noteOpened, openedSwaps } from '$lib/swap/opened';
import { SESSION } from './samples';
import SwapsRunning, { RUNNING_WORDS } from './SwapsRunning.svelte';

const held = vi.hoisted(() => ({ goto: vi.fn(), read: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: held.goto }));
vi.mock('./swap', async (real) => ({
	...(await real<typeof import('./swap')>()),
	readSession: held.read
}));

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

beforeEach(() => localStorage.clear());

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	vi.clearAllMocks();
});

async function draw(): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(SwapsRunning, { target: host });
	for (let turn = 0; turn < 8; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
	return host;
}

it('says so when nothing is in progress, and asks the server for nothing', async () => {
	const drawn = await draw();
	expect(drawn.textContent).toContain(RUNNING_WORDS.none);
	expect(held.read).not.toHaveBeenCalled();
});

it('names a running swap by its device, says what it waits for, and opens it', async () => {
	noteOpened('S1');
	held.read.mockResolvedValue({ ...SESSION, state: 'waiting', role: 'host', peer_device: null });
	const drawn = await draw();
	expect(drawn.textContent).toContain(RUNNING_WORDS.started);
	expect(drawn.textContent).toContain(RUNNING_WORDS.forToken);
	[...drawn.querySelectorAll('button')]
		.find((one) => one.textContent?.trim() === RUNNING_WORDS.open)
		?.click();
	expect(held.goto).toHaveBeenCalledWith('/swap?session=S1');
});

it('drops a swap that has ended or gone, and keeps one the server could not be asked about', async () => {
	noteOpened('GONE');
	noteOpened('ENDED');
	noteOpened('AWAY');
	held.read.mockImplementation(async (id: string) => {
		if (id === 'ENDED') return { ...SESSION, id, state: 'ended' };
		if (id === 'GONE') throw new ApiError(404, 'gone');
		throw new Error('offline');
	});
	const drawn = await draw();
	expect(drawn.textContent).toContain(RUNNING_WORDS.none);
	expect(openedSwaps()).toEqual(['AWAY']);
});
