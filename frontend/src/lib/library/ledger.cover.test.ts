// SPDX-License-Identifier: AGPL-3.0-or-later
/* Undoing every decision a folded line stands for. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { undoAll } from './ledger';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

beforeEach(() => {
	post.mockResolvedValue({ undone: 3, of: 4 });
});

afterEach(() => {
	post.mockReset();
});

it('undoes only what the filters in force left on the line, and says how many moved', async () => {
	await expect(undoAll('e/1', { kind: 'tag', verb: 'add', decisions: true })).resolves.toEqual({
		undone: 3,
		of: 4
	});
	expect(post).toHaveBeenCalledExactlyOnceWith('/ledger/e%2F1/undo-all', {
		query: { kind: 'tag', verb: 'add', decisions: true }
	});
});

it('sends no filter where none is chosen', async () => {
	await undoAll('e1', { kind: '', verb: '', decisions: false });
	expect(post).toHaveBeenCalledExactlyOnceWith('/ledger/e1/undo-all', {
		query: { kind: undefined, verb: undefined, decisions: undefined }
	});
});
