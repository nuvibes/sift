// SPDX-License-Identifier: AGPL-3.0-or-later
/* A shuffled run handed a file it was not standing on, and one whose next files cannot be read. */
import { expect, it, vi } from 'vitest';

import { Walk, type Step } from './run.svelte';

const step = (id: string): Step => ({ id, runs: true });
const START = step('start');
const ON = { pictures: true };

it('carries on from a file it was handed, and Back goes through that file', async () => {
	const shuffled = vi.fn(async () => ['a', 'b', 'c'].map(step));
	const walk = new Walk(START, { held: [], more: { total: 3, shuffled, inOrder: vi.fn() } }, 7);
	expect(await walk.next('start', ON)).toBe('a');
	expect(await walk.next('b', ON)).toBe('c');
	expect(walk.previous('c')).toBe('b');
	expect(walk.previous('b')).toBe('a');
	expect(walk.previous('a')).toBe('start');
});

it('goes round what it has where the next files cannot be read', async () => {
	const shuffled = vi
		.fn<(offset: number, limit: number, seed: number) => Promise<Step[]>>()
		.mockResolvedValueOnce([step('a'), step('b')])
		.mockRejectedValue(new Error('no'));
	const walk = new Walk(START, { held: [], more: { total: 10, shuffled, inOrder: vi.fn() } }, 7);
	expect(await walk.next('start', ON)).toBe('a');
	expect(await walk.next('a', ON)).toBe('b');
	expect(await walk.peek('b', { ...ON, wraps: false })).toBeNull();
	expect(await walk.next('b', ON)).toBe('start');
	expect(shuffled.mock.calls.map(([offset, , seed]) => [offset, seed])).toEqual([
		[0, 7],
		[2, 7]
	]);
});

it('shuffles what it read of a list read whole, where the rest cannot be read', async () => {
	const inOrder = vi
		.fn<(offset: number, limit: number) => Promise<Step[]>>()
		.mockResolvedValueOnce([step('b')])
		.mockRejectedValue(new Error('no'));
	const walk = new Walk(START, {
		held: [step('a')],
		more: { total: 10, shuffled: null, inOrder }
	});
	const first = await walk.next('start', ON);
	const second = await walk.next(first!, ON);
	expect([first, second].sort()).toEqual(['a', 'b']);
	expect(await walk.next(second!, { ...ON, wraps: false })).toBeNull();
	expect(inOrder.mock.calls.map(([offset]) => offset)).toEqual([0, 1]);
});
