// SPDX-License-Identifier: AGPL-3.0-or-later
/* The next page of the files one press named, from the ledger and from the page it was done on. */
import { beforeEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('./client', () => ({ api: { get, post: vi.fn() } }));

import { pressFiles, pressFilesOn } from './history';

const PAGE = { files: [], total: 40 };

beforeEach(() => {
	get.mockReset().mockResolvedValue(PAGE);
});

it('is asked of the ledger by the press, from where the last page ended', async () => {
	expect(await pressFiles('e/1', 20)).toBe(PAGE);
	expect(get).toHaveBeenCalledWith('/ledger/e%2F1/files', { query: { offset: 20 } });
});

it.each([
	['collection', '/collections/x1/history/e1/files'],
	['photo_set', '/photo-sets/x1/history/e1/files'],
	['site', '/sites/x1/history/e1/files'],
	['song', '/songs/x1/history/e1/files']
] as const)('is asked of the %s it was done on', async (on, address) => {
	expect(await pressFilesOn(on, 'x1', 'e1', 0)).toBe(PAGE);
	expect(get).toHaveBeenCalledWith(address, { query: { offset: 0 } });
});
