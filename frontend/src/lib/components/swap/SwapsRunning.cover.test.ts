/* Swaps in progress past the first read, and one in a state with no words of its own. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import SwapsRunning, { RUNNING_WORDS } from './SwapsRunning.svelte';

const mocks = vi.hoisted(() => ({ read: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	runningSwaps: mocks.read
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

const swap = (at: number, state = 'transferring') => ({
	session_id: `s${at}`,
	started_at: 1_757_000_000,
	role: 'host',
	two_way: false,
	only: null,
	state,
	device: null,
	device_name: null,
	guest_name: `reed ${at}`,
	rejoin_until: null,
	retry_at: null
});
const rows = () => [...document.querySelectorAll('.named')].map(words);

async function draw() {
	drawn = mount(SwapsRunning, { target: document.body }) as Record<string, unknown>;
	await settle();
}

it('are read further once the ones held are all shown', async () => {
	mocks.read.mockImplementation(async (_from: number, count: number) => ({
		items: Array.from({ length: Math.min(count, 27) }, (_, at) => swap(at)),
		total: 27
	}));
	await draw();

	for (let press = 0; press < 10 && rows().length < 27; press += 1) {
		document.querySelector<HTMLButtonElement>('.show-more button')!.click();
		await settle();
	}

	expect(rows()).toHaveLength(27);
	expect(mocks.read.mock.calls).toEqual([
		[0, 25],
		[0, 27]
	]);
});

it('are read past what the server hands over in one answer', async () => {
	mocks.read.mockImplementation(async (from: number, count: number) => ({
		items: Array.from({ length: Math.min(count, 230 - from) }, (_, at) => swap(from + at)),
		total: 230
	}));
	await draw();

	for (let press = 0; press < 6; press += 1) {
		document.querySelector<HTMLButtonElement>('.show-more [data-step="more"]')!.click();
		await settle();
		await settle();
	}

	expect(rows()).toHaveLength(230);
	expect(mocks.read.mock.calls.every(([, count]) => count <= 200)).toBe(true);
	expect(mocks.read.mock.calls.slice(-2), 'the last step read more than it needed').toEqual([
		[0, 200],
		[200, 30]
	]);
});

it('says to open one that is at any other step', async () => {
	mocks.read.mockResolvedValue({ items: [swap(1, 'confirmed')], total: 1 });
	await draw();

	expect(rows()[0]).toContain('reed 1');
	expect(rows()[0].endsWith(RUNNING_WORDS.goOn)).toBe(true);
});
