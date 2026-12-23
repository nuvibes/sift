// SPDX-License-Identifier: AGPL-3.0-or-later
/* A page's tabs where their numbers cannot be read, and a tab's search box as it is typed in. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

import { goto } from '$app/navigation';
import { loadCounts, NAME_WORDS, TabWords } from './related.svelte';

let box: Record<string, unknown> | undefined;
afterEach(() => {
	if (box) void unmount(box);
	box = undefined;
});

it('draws no number rather than a nought where they could not be read', async () => {
	get.mockRejectedValue(new Error('no'));
	expect(await loadCounts('person', 'p1')).toEqual({});
	expect(get).toHaveBeenCalledWith('/related/person/p1');
});

it('puts what is typed in the address under its own name, and nothing that is there already', () => {
	let words: TabWords | undefined;
	box = mount((() => void (words = new TabWords(NAME_WORDS))) as unknown as Component, {
		target: document.body
	});
	flushSync();
	words!.write('');
	expect(goto).not.toHaveBeenCalled();
	words!.write('dune');
	expect(goto).toHaveBeenCalledTimes(1);
	const [address, how] = vi.mocked(goto).mock.calls[0];
	const asked = new URL(String(address), 'http://localhost').searchParams;
	expect([...asked]).toEqual([[NAME_WORDS, 'dune']]);
	expect(how).toEqual({ replace: true, reset: false });
});
