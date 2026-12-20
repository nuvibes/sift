/* Undo of a library's change of location: the same folders, planned from where they are now back
 * to where they were, through the same plan and check as any change; nothing without a last one. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn();
const get = vi.fn();

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: {
		get: (path: string) => get(path),
		post: (path: string, init: unknown) => post(path, init),
		put: vi.fn(),
		del: vi.fn()
	}
}));

import { ChangeLocation } from './change-location.svelte';

const LAST = {
	id: 'change-1',
	root_ids: ['films'],
	from_start: '\\\\nas\\Stash',
	to_start: '\\\\other\\Stash',
	moved_at: 1_700_000_000
};

function planned(rootId: string) {
	return {
		root_id: rootId,
		name: rootId,
		path: `\\\\other\\Stash\\${rootId}`,
		new_path: `\\\\nas\\Stash\\${rootId}`
	};
}

beforeEach(() => {
	post.mockReset();
	get.mockReset();
});

describe('Undo of a change of location', () => {
	it('plans the same folders from the new place back to the old one', async () => {
		get.mockResolvedValue(LAST);
		post.mockResolvedValue({ folders: [planned('films'), planned('photos')] });
		const moving = new ChangeLocation();
		await moving.loadLast();
		await moving.undo();
		expect(post.mock.calls).toEqual([
			[
				'/library/roots/change-location/plan',
				{ body: { old_start: '\\\\other\\Stash', new_start: '\\\\nas\\Stash' } }
			]
		]);
		expect(moving.chosen).toEqual(['films']);
		expect(moving.check).toBeNull();
	});

	it('does nothing when no change is on record', async () => {
		get.mockResolvedValue(null);
		const moving = new ChangeLocation();
		await moving.loadLast();
		await moving.undo();
		expect(post).not.toHaveBeenCalled();
		expect(moving.planned).toBeNull();
	});
});
