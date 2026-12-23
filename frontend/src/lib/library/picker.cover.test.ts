// SPDX-License-Identifier: AGPL-3.0-or-later
/* A folder ticked and then unticked. */
import { beforeEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

import { Picker } from './picker.svelte';

const BEACH = { name: 'beach', path: '/media/beach' };
const DUNES = { name: 'dunes', path: '/media/dunes' };

beforeEach(() => {
	get.mockReset().mockResolvedValue({ writable: true });
});

it('is taken off by a second press, and the others stay', async () => {
	const picker = new Picker();
	await picker.choose(BEACH);
	await picker.choose(DUNES);
	await picker.choose(BEACH);
	expect(picker.isChosen(BEACH.path)).toBe(false);
	expect(picker.chosen).toEqual([{ ...DUNES, writable: true, checked: true }]);
	expect(get, 'unticking asks nothing').toHaveBeenCalledTimes(2);
});

it('stays off when the answer about it comes after it was unticked', async () => {
	let answer = (_listing: { writable: boolean }) => {};
	get.mockReturnValueOnce(new Promise((done) => (answer = done)));
	const picker = new Picker();
	const ticking = picker.choose(BEACH);
	expect(picker.isChosen(BEACH.path)).toBe(true);
	picker.unchoose(BEACH.path);
	answer({ writable: true });
	await ticking;
	expect(picker.chosen).toEqual([]);
});
