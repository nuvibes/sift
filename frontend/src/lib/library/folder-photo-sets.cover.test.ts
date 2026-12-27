// SPDX-License-Identifier: AGPL-3.0-or-later
/* Creating Photo Sets from folders, or undoing it, where the server refuses. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ show: vi.fn(), post: vi.fn(), undo: vi.fn() }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/history', () => ({ undoDecision: mocks.undo }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: mocks.post }
}));

import { ApiError } from '$lib/api/client';
import { createSetsFrom } from './folder-photo-sets';

const REFUSED = new ApiError(409, 'Conflict', 'A scan is running.');
const DROPPED = new Error('dropped');
const onchanged = vi.fn();

beforeEach(() => {
	vi.resetAllMocks();
});

it("says the server's reason, or its own where there is none, and changes nothing", async () => {
	mocks.post.mockRejectedValueOnce(REFUSED).mockRejectedValueOnce(DROPPED);
	await createSetsFrom(['f1'], onchanged);
	await createSetsFrom(['f1'], onchanged);
	expect(mocks.show.mock.calls).toEqual([
		['A scan is running.', { tone: 'error', failure: expect.anything() }],
		['No Photo Set could be created', { tone: 'error', failure: expect.anything() }]
	]);
	expect(onchanged).not.toHaveBeenCalled();
});

it('says why an Undo did not go through, and leaves the screen as it is', async () => {
	const zip = { folder_id: 'f1', name: 'trip.zip', photo_set_id: null };
	const made = { id: 's1', name: 'beach', folder_id: 'f1', zip: null, pictures: 2, filling: false };
	mocks.post.mockResolvedValue({ created: [made], left: [], receipt: 'r1' });
	await createSetsFrom(['f1'], onchanged, [zip]);
	expect(mocks.post).toHaveBeenCalledWith('/photo-sets/from-folders', {
		body: { folder_ids: ['f1'], zips: [{ folder_id: 'f1', name: 'trip.zip' }] }
	});
	expect(onchanged).toHaveBeenCalledTimes(1);

	const { action } = mocks.show.mock.calls[0][1];
	mocks.undo.mockRejectedValueOnce(REFUSED).mockRejectedValueOnce(DROPPED);
	action.run();
	await vi.waitFor(() =>
		expect(mocks.show).toHaveBeenLastCalledWith('A scan is running.', {
			tone: 'error',
			failure: expect.anything()
		})
	);
	action.run();
	await vi.waitFor(() =>
		expect(mocks.show).toHaveBeenLastCalledWith("Sift couldn't undo creating the Photo Sets", {
			tone: 'error',
			failure: expect.anything()
		})
	);
	expect(onchanged).toHaveBeenCalledTimes(1);
});
