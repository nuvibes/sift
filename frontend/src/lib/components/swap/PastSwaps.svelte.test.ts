import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import PastSwaps from './PastSwaps.svelte';
import { RE_ASKED_EVERY_MS, asTheFeed, jobChanges } from '$lib/library/changes.svelte';

/*
 * Settings > Swaps > Past swaps: every swap that has ended, newest first, a page at a time, each
 * opening its receipt under its row.
 */

vi.mock('$lib/components/swap/swap', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	pastSwaps: vi.fn()
}));
vi.mock('$lib/components/swap/receipt', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	readReceipt: vi.fn(() => new Promise(() => undefined))
}));

const { pastSwaps } = await import('$lib/components/swap/swap');
const { readReceipt } = await import('$lib/components/swap/receipt');
const read = vi.mocked(pastSwaps);

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => vi.clearAllMocks());

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
});

async function draw(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(PastSwaps, { target: host });
	await settle();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 5; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

function swap(n: number, over: Record<string, unknown> = {}) {
	return {
		session_id: `S${n}`,
		started_at: 1_790_000_000 + n,
		ended_at: 1_790_000_100 + n,
		role: 'guest' as const,
		two_way: false,
		only: null,
		device: 'ABCD-EFGH',
		device_name: null,
		files: 3,
		bytes: 3_000_000,
		back_files: 0,
		back_bytes: 0,
		reason: 'done',
		undone: false,
		...over
	};
}

function said(): string {
	return (host.textContent ?? '').replace(/\s+/g, ' ').trim();
}

describe('past swaps', () => {
	it('lists each with whom, which way, how much, how it ended and whether it was undone', async () => {
		read.mockResolvedValue({
			swaps: [
				swap(2, { role: 'host', device_name: 'Hollis', reason: 'ended by you' }),
				swap(1, { undone: true }),
				swap(0, { two_way: true, back_files: 2, back_bytes: 1_000_000 })
			],
			total: 3
		});
		await draw();
		expect(read).toHaveBeenCalledWith(0, 25);
		const text = said();
		// The name alone in the cell; the device code is in its tooltip.
		expect(text).toContain('Hollis');
		expect(text).not.toContain('Hollis (ABCD-EFGH)');
		expect(text).toContain('Sent');
		expect(text).toContain('Received');
		expect(text).toContain('Sent and received');
		expect(text).toContain('3 files, 3.0 MB');
		expect(text).toContain('5 files, 4.0 MB');
		expect(text).toContain('You ended the swap');
		expect(text).toContain('Done. Undone');
		// A page of 25 holds them all: no pager.
		expect(host.querySelector('nav')).toBeNull();
	});

	it('opens a receipt under its row, and closes it again', async () => {
		read.mockResolvedValue({ swaps: [swap(1)], total: 1 });
		await draw();
		const press = [...host.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Show receipt'
		);
		press?.click();
		await settle();
		expect(readReceipt).toHaveBeenCalledWith('S1');
		expect(press?.getAttribute('aria-expanded')).toBe('true');
		expect(said()).toContain('Hide receipt');
		press?.click();
		await settle();
		expect(said()).not.toContain('Hide receipt');
	});

	it('says when there are none, and when they cannot be read', async () => {
		read.mockResolvedValue({ swaps: [], total: 0 });
		await draw();
		expect(said()).toContain("You haven't finished a swap yet.");
		unmount(drawn!);
		host.remove();
		read.mockRejectedValue(new Error('offline'));
		await draw();
		expect(said()).toContain("Past swaps couldn't be loaded.");
	});

	const receipts = () =>
		[...host.querySelectorAll('button')].filter(
			(one) => one.textContent?.trim() === 'Show receipt'
		);
	const showMore = () =>
		[...host.querySelectorAll('button')].find((one) =>
			/^Show \d+ more$/.test(one.textContent?.trim() ?? '')
		);

	it('shows the five newest, then more by a press, saying how many the press adds', async () => {
		read.mockResolvedValue({ swaps: Array.from({ length: 7 }, (_, n) => swap(n)), total: 7 });
		await draw();
		expect(receipts()).toHaveLength(5);
		expect(showMore()?.textContent?.trim()).toBe('Show 2 more');
		showMore()!.click();
		await settle();
		expect(receipts()).toHaveLength(7);
		expect(said()).toContain('7 of 7 swaps');
	});

	it('draws no Show more where five or fewer have ended', async () => {
		read.mockResolvedValue({ swaps: Array.from({ length: 5 }, (_, n) => swap(n)), total: 5 });
		await draw();
		expect(showMore()).toBeUndefined();
	});

	it('reads the next page from the server when a step reaches past the one held', async () => {
		read.mockResolvedValueOnce({ swaps: Array.from({ length: 25 }, (_, n) => swap(n)), total: 30 });
		read.mockResolvedValueOnce({
			swaps: Array.from({ length: 5 }, (_, n) => swap(25 + n)),
			total: 30
		});
		await draw();
		for (let step = 0; step < 3; step += 1) {
			showMore()!.click();
			await settle();
		}
		expect(read).toHaveBeenLastCalledWith(25, 25);
		expect(receipts()).toHaveLength(30);
	});

	it('keeps every swap shown when a job bell reads the list again', async () => {
		read.mockImplementation(async (from: number, count: number) => {
			const length = Math.min(count, 200, 300 - from);
			return { swaps: Array.from({ length }, (_, n) => swap(from + n)), total: 300 };
		});
		await draw();
		while (showMore()) {
			showMore()!.click();
			await settle();
			await settle();
		}
		expect(receipts()).toHaveLength(300);
		read.mockClear();
		jobChanges.changed();
		await settle();
		expect(read.mock.calls).toEqual([
			[0, 200],
			[200, 100]
		]);
		expect(receipts()).toHaveLength(300);
	});

	it('reads the list once for a run of job bells, and once more when the run is over', async () => {
		vi.useFakeTimers();
		try {
			read.mockResolvedValue({ swaps: [swap(1)], total: 1 });
			await draw();
			expect(read).toHaveBeenCalledTimes(1);
			for (let ring = 0; ring < 5; ring += 1) {
				asTheFeed(() => jobChanges.changed());
				await settle();
			}
			expect(read).toHaveBeenCalledTimes(2);
			expect(said()).toContain('ABCD-EFGH');
			await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS);
			expect(read).toHaveBeenCalledTimes(3);
		} finally {
			vi.useRealTimers();
		}
	});
});
