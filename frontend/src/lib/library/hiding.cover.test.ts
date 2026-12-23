// SPDX-License-Identifier: AGPL-3.0-or-later
/* An Undo of a hide that brings back only some of the files, or none of them. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ show: vi.fn(), changed: vi.fn(), opened: vi.fn() }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/library/changes.svelte', () => ({ libraryChanges: { changed: mocks.changed } }));
vi.mock('$lib/shell/vault.svelte', () => ({
	vaultPrompt: { ask: vi.fn(), opened: mocks.opened }
}));

import type { BulkWriteDone } from './bulk';
import { setHidden } from './hiding';

const done = (changed: number, skipped: number): BulkWriteDone => ({
	changed,
	skipped,
	reason: 'The file is gone.',
	reason_many: 'The files are gone.',
	vault_locked: false
});

/** Hide two files, then press Undo and let it be answered with `back`. */
async function hideAndUndo(back: BulkWriteDone) {
	const setMany = vi.fn().mockResolvedValueOnce(done(2, 0)).mockResolvedValueOnce(back);
	await setHidden(['a', 'b'], true, { noun: 'file', set: vi.fn(), setMany });
	const { action } = mocks.show.mock.calls[0][1];
	action.run();
	await vi.waitFor(() => expect(mocks.show).toHaveBeenCalledTimes(2));
	await setMany.mock.results[1].value;
	expect(setMany).toHaveBeenLastCalledWith(['a', 'b'], false);
	return mocks.show.mock.calls[1];
}

beforeEach(() => vi.clearAllMocks());

it('says which did not come back, and reads the walls again for the one that did', async () => {
	const [said, how] = await hideAndUndo(done(1, 1));
	expect(said).toBe("One file couldn't be included. The file is gone.");
	expect(how.tone).toBe('info');
	await vi.waitFor(() => expect(mocks.changed).toHaveBeenCalledTimes(1));
});

it('says none came back, asks for no PIN, and leaves the walls alone', async () => {
	const [said, how] = await hideAndUndo(done(0, 2));
	expect(said).toBe("2 files couldn't be included. The files are gone.");
	expect(how.tone).toBe('error');
	expect(mocks.opened).not.toHaveBeenCalled();
	expect(mocks.changed).not.toHaveBeenCalled();
});
