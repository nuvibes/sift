import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import SwapPartners from './SwapPartners.svelte';

/*
 * The devices a swap met, by the name given them here: listed with how often and when, renamed,
 * and forgotten.
 */

const went = vi.hoisted(() => [] as string[]);
vi.mock('$app/navigation', () => ({ goto: async (to: string) => void went.push(to) }));

vi.mock('$lib/components/swap/swap', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	swapPartners: vi.fn(),
	namePartner: vi.fn(),
	forgetPartner: vi.fn()
}));

const { swapPartners, namePartner, forgetPartner } = await import('$lib/components/swap/swap');
const list = vi.mocked(swapPartners);
const name = vi.mocked(namePartner);
const forget = vi.mocked(forgetPartner);

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | undefined;
const NOW = Math.floor(Date.now() / 1000);

beforeEach(() => vi.clearAllMocks());

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
});

async function draw(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(SwapPartners, { target: host });
	for (let turn = 0; turn < 5; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

describe("devices you've swapped with", () => {
	it('lists each by the name given it, with how often and when', async () => {
		list.mockResolvedValue([
			{ device: 'abcd1234', name: 'Hollis Danforth', first_at: 1, last_at: NOW - 30, swaps: 3 },
			{ device: 'efgh5678', name: null, first_at: 1, last_at: NOW - 30, swaps: 1 }
		]);
		await draw();
		const text = host.textContent ?? '';
		expect(text).toContain('Hollis Danforth (ABCD-1234)');
		expect(text).toContain('3 swaps, the last just now');
		expect(text).toContain('EFGH-5678');
		expect(text).toContain('1 swap, just now');
		expect(host.querySelector('details.more summary')?.textContent).toBe(
			"More about devices you've swapped with"
		);
	});

	it('has Swap again on each row, opening the Swap page for that device', async () => {
		went.length = 0;
		list.mockResolvedValue([
			{ device: 'abcd1234', name: 'Hollis', first_at: 1, last_at: NOW - 30, swaps: 3 }
		]);
		await draw();
		const again = [...host.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Swap again'
		);
		again?.click();
		expect(went).toEqual(['/swap?again=abcd1234']);
	});

	it('shows the first five, and five more a press', async () => {
		list.mockResolvedValue(
			Array.from({ length: 7 }, (_, at) => ({
				device: `abcd123${at}`,
				name: null,
				first_at: 1,
				last_at: NOW - 30,
				swaps: 1
			}))
		);
		await draw();
		const rows = () =>
			[...host.querySelectorAll('button')].filter((one) => one.textContent?.trim() === 'Swap again')
				.length;
		expect(rows()).toBe(5);
		const more = [...host.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Show 2 more'
		);
		more?.click();
		flushSync();
		expect(rows()).toBe(7);
	});

	it('says when there is nobody yet', async () => {
		list.mockResolvedValue([]);
		await draw();
		expect(host.textContent).toContain("You haven't swapped with another device yet.");
		expect(name).not.toHaveBeenCalled();
		expect(forget).not.toHaveBeenCalled();
	});
});
