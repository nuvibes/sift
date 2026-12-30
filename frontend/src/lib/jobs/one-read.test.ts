// SPDX-License-Identifier: AGPL-3.0-or-later
/* One read at a time, and none lost: a read asked for while one is out is made after it. */
import { expect, it } from 'vitest';
import { OneRead } from './one-read';

it('reads once more for everybody who asked while a read was out', async () => {
	let read = 0;
	const reads = new OneRead(async () => {
		read += 1;
		await Promise.resolve();
	});
	await Promise.all([reads.ask(), reads.ask(), reads.ask()]);
	expect(read).toBe(2);
});

it('loses no read asked for in the moment one ends', async () => {
	for (let turns = 0; turns < 8; turns += 1) {
		let read = 0;
		const reads = new OneRead(async () => {
			read += 1;
		});
		void reads.ask();
		for (let turn = 0; turn < turns; turn += 1) await Promise.resolve();
		const before = read;
		await reads.ask();
		expect(read, `asked ${turns} turns after`).toBeGreaterThan(before);
	}
});

it('is ready to read again after one that failed', async () => {
	let read = 0;
	const reads = new OneRead(() => {
		read += 1;
		return read === 1 ? Promise.reject(new Error('gone')) : Promise.resolve();
	});
	await expect(reads.ask()).rejects.toThrow('gone');
	await reads.ask();
	expect(read).toBe(2);
});
