import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import PastSwaps from './PastSwaps.svelte';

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
		expect(text).toContain('Hollis (ABCD-EFGH)');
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
			(one) => one.textContent?.trim() === 'Receipt'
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

	it('pages through more than one page', async () => {
		read.mockResolvedValue({ swaps: Array.from({ length: 25 }, (_, n) => swap(n)), total: 30 });
		await draw();
		const next = host.querySelector<HTMLButtonElement>('button[aria-label^="Next"]');
		expect(next).not.toBeNull();
		next?.click();
		await settle();
		expect(read).toHaveBeenLastCalledWith(25, 25);
	});
});
