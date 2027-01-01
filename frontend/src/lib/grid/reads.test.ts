// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, it, vi } from 'vitest';

import { Reads } from './reads';

it('takes an answer nothing was written beside, once', async () => {
	const take = vi.fn();
	await new Reads().begin().settle(async () => 'page', take);
	expect(take.mock.calls).toEqual([['page']]);
});

it('asks again for as long as writes overtake the answer, and takes the last', async () => {
	const reads = new Reads();
	const take = vi.fn();
	let asked = 0;

	await reads.begin().settle(async () => {
		asked += 1;
		if (asked < 3) reads.wrote();
		return asked;
	}, take);

	expect(take.mock.calls).toEqual([[3]]);
});

it('drops an answer once a newer read has begun, and asks no more for it', async () => {
	const reads = new Reads();
	const [first, take] = [reads.begin(), vi.fn()];
	const ask = vi.fn(async () => {
		reads.wrote();
		return 'old';
	});

	const settling = first.settle(ask, take);
	const second = reads.begin();
	await settling;

	expect([ask.mock.calls.length, take.mock.calls.length]).toEqual([1, 0]);
	expect([first.latest(), second.latest()]).toEqual([false, true]);
});
