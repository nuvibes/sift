// SPDX-License-Identifier: AGPL-3.0-or-later
/* A rule for moving files that the server refuses to add a folder for, remove or run. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: mocks
}));

import { ApiError } from '$lib/api/client';
import { MoveRules } from './move-rules.svelte';

let rules: MoveRules;

beforeEach(() => {
	vi.resetAllMocks();
	rules = new MoveRules();
});

it('saves no rule where the folder to move to could not be added, and says why', async () => {
	mocks.post.mockRejectedValue(new ApiError(409, 'Conflict', 'That folder is offline.'));
	expect(await rules.addTargetAndPut('C:\\Fast', 'D:\\Shelf', 'finished')).toBe(
		'That folder is offline.'
	);
	expect(mocks.post).toHaveBeenCalledWith('/library/roots', {
		body: { abs_path: 'D:\\Shelf', scan: true }
	});
	expect(mocks.put).not.toHaveBeenCalled();
	expect(rules.busy, 'the sheet can be pressed again').toBe(false);
});

it('says why a rule stays, and does not read the list again', async () => {
	mocks.del.mockRejectedValue(new ApiError(409, 'Conflict', 'Files are moving now.'));
	expect(await rules.remove('m1')).toBe('Files are moving now.');
	expect(mocks.del).toHaveBeenCalledWith('/organize/rules/m1');
	expect(mocks.get).not.toHaveBeenCalled();
});

it('says why files could not be moved now, in the message where there is no detail', async () => {
	mocks.post.mockRejectedValue(new ApiError(503, 'Sift is busy'));
	expect(await rules.moveNow('m1')).toBe('Sift is busy');
	expect(mocks.post).toHaveBeenCalledWith('/organize/rules/move', { query: { rule_id: 'm1' } });
});
