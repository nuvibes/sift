// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Disagreements tab's requests, and what it draws while recognition is off. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import {
	answerDisagreements,
	disagreeingPeople,
	disagreementsOf,
	filedFrom
} from '$lib/organize/disagreements';

beforeEach(() => {
	vi.spyOn(api, 'get');
	vi.spyOn(api, 'post').mockResolvedValue({ changed: 1 } as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('reading the tab', () => {
	it('asks for the people, and for one page of one of them', async () => {
		vi.mocked(api.get).mockResolvedValue({ people: [], total: 4 } as never);

		expect((await disagreeingPeople()).total).toBe(4);
		await disagreementsOf('p/1', { limit: 60, offset: 120 });

		expect(vi.mocked(api.get).mock.calls).toEqual([
			['/faces/disagreements'],
			['/faces/disagreements/p%2F1', { query: { limit: 60, offset: 120 } }]
		]);
	});

	it('is empty, not broken, while recognition is off', async () => {
		vi.mocked(api.get).mockRejectedValue(new ApiError(409, 'off'));

		await expect(disagreeingPeople()).resolves.toEqual({ people: [], total: 0 });
		await expect(disagreementsOf('p1', { limit: 60, offset: 0 })).resolves.toMatchObject({
			items: [],
			total: 0
		});
	});

	it('hands any other failure to the screen', async () => {
		vi.mocked(api.get).mockRejectedValue(new ApiError(500, 'broken'));
		await expect(disagreeingPeople()).rejects.toThrow('broken');
	});
});

describe('answering', () => {
	it('names the files for a page or a pick, and none for all of them', async () => {
		await answerDisagreements('p1', true, 'all', ['f1']);
		await answerDisagreements('p1', false, 'picked' as never, ['f1', 'f2']);

		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/faces/disagreements/p1', { body: { yes: true, scope: 'all' } }],
			[
				'/faces/disagreements/p1',
				{ body: { yes: false, scope: 'picked', asset_ids: ['f1', 'f2'] } }
			]
		]);
	});
});

it.each([
	['folder', 'Added from a folder name'],
	['stash_box', 'Added by a stash-box'],
	['filename', 'Added from the filename'],
	['metadata', "Added from the file's details"],
	['watermark', 'Added from a watermark'],
	[null, 'Added by Sift']
])('says where a name from %s came from', (source, words) => {
	expect(filedFrom(source)).toBe(words);
});
