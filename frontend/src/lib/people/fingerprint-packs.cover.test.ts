// SPDX-License-Identifier: AGPL-3.0-or-later
/* The fingerprint files taken in: listed, and taken out one at a time. */
import { expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), del: vi.fn() }));
vi.mock('$lib/api/client', () => ({ api: mocks }));

import { installedPacks, removePack } from './fingerprint-packs';

it('lists what the server holds, in its order', async () => {
	const items = [{ id: 'k2' }, { id: 'k1' }];
	mocks.get.mockResolvedValue({ items });
	expect(await installedPacks()).toEqual(items);
	expect(mocks.get).toHaveBeenCalledWith('/faces/packs');
});

it('takes out the one named, and answers with what went', async () => {
	const removed = { people: 3 };
	mocks.del.mockResolvedValue(removed);
	expect(await removePack('k/1')).toBe(removed);
	expect(mocks.del).toHaveBeenCalledWith('/faces/packs/k%2F1');
});
