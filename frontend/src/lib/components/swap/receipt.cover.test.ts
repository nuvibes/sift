/* A swap's receipt: the pages it is read by, its Undo, and how it says the swap ended. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { headlineWords, readListed, readReceipt, undoSwap, type ReceiptThing } from './receipt';

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

const thing = (id: string): ReceiptThing => ({
	gone: false,
	id,
	kind: 'asset',
	name: `${id}.mp4`,
	reason: null
});

beforeEach(() => {
	get.mockReset();
	post.mockReset();
});

describe('reading a receipt', () => {
	it('asks for the one swap, and its Undo answers with the receipt after it', async () => {
		const before = { files: 3 };
		const after = { files: 0 };
		get.mockResolvedValue(before);
		post.mockResolvedValue(after);

		expect(await readReceipt('s/1')).toBe(before);
		expect(get).toHaveBeenCalledExactlyOnceWith('/swap/receipts/s%2F1');
		expect(await undoSwap('s/1')).toBe(after);
		expect(post).toHaveBeenCalledExactlyOnceWith('/swap/receipts/s%2F1/undo');
	});

	it('reads what a count stands for a hundred at a time', async () => {
		const things = [thing('f1'), thing('f2')];
		get.mockResolvedValue({ things, total: 102, unlisted: 0, withheld: 0 });
		expect(await readListed('s/1', 'refused', 100)).toEqual({
			files: things,
			listed: 102,
			rest: []
		});
		expect(get).toHaveBeenCalledExactlyOnceWith('/swap/receipts/s%2F1/listed/refused', {
			query: { offset: 100, limit: 100 }
		});
	});

	it('says how many more there are that it cannot name, and why', async () => {
		get.mockResolvedValue({ things: [], total: 0, unlisted: 1200, withheld: 2 });
		expect((await readListed('s1', 'kept', 0)).rest).toEqual([
			"2 more you can't be shown",
			`${(1200).toLocaleString()} more the receipt kept no name for`
		]);
	});
});

describe('how a swap ended', () => {
	const ended = (
		reason: string | null,
		more: Partial<Parameters<typeof headlineWords>[0]> = {}
	): string =>
		headlineWords({ reason, two_way: false, device: 'NY-711', device_name: null, ...more });

	it.each<[string | null, string]>([
		['done', 'Done'],
		['ended by you', 'You ended the swap'],
		['ended by them', 'NY-711 ended the swap'],
		['lost', 'The connection to NY-711 was lost'],
		['disk full', 'This device ran out of disk space'],
		['not taken', "NY-711 didn't accept the token"],
		['not reached', "Sift couldn't reach NY-711"],
		['tunnel down', "Your tunnel couldn't carry the swap"],
		['device key', "Sift couldn't open the key for your device id"],
		['something new', 'The swap ended'],
		[null, 'The swap ended']
	])('%s is said in words', (reason, said) => {
		expect(ended(reason)).toBe(said);
	});

	it('calls one that went both ways an exchange', () => {
		expect(ended('ended by you', { two_way: true })).toBe('You ended the exchange');
		expect(ended(null, { two_way: true })).toBe('The exchange ended');
	});

	it('names the device where it can, and starts the sentence with a capital where it cannot', () => {
		expect(ended('ended by them', { device_name: 'studio' })).toBe(
			'studio (NY-711) ended the swap'
		);
		expect(ended('not taken', { device: null })).toBe("Another device didn't accept the token");
		expect(ended('lost', { device: null })).toBe('The connection to another device was lost');
	});
});
