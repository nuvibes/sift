// SPDX-License-Identifier: AGPL-3.0-or-later
/* A merge of songs, whose answer the sheet reads as it reads a merge of people. */
import { beforeEach, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { post }
}));

import { place } from '$lib/components/common/toast-pieces';
import { begunWords, mergeSeveral, weighSeveral } from './merge.svelte';

const ANSWER = { into_name: 'low tide', from_names: ['ebb', 'slack'], files: 9, job_id: null };

beforeEach(() => {
	post.mockReset().mockResolvedValue(ANSWER);
});

it('names every song going, and counts their files and nothing else', async () => {
	const weighed = await weighSeveral('song', ['s1', 's2', 's3'], 's3');
	expect(post).toHaveBeenCalledWith('/songs/weigh-merge', {
		body: { songs: ['s1', 's2', 's3'], into: 's3' }
	});
	expect(weighed).toMatchObject({ into_name: 'low tide', from_name: 'ebb, slack', files: 9 });
	const { into_name, from_name, files, job_id, hidden_by, name_held, ...rest } = weighed;
	expect(Object.values(rest).every((one) => one === 0 || (one as []).length === 0)).toBe(true);
	expect([into_name, from_name, files]).toEqual(['low tide', 'ebb, slack', 9]);
	expect([job_id, hidden_by, name_held]).toEqual([null, null, false]);
});

it('says a large one has begun, once it is handed to a task', async () => {
	expect(begunWords(await mergeSeveral('song', ['s1'], 's3'))).toBeNull();
	post.mockResolvedValue({ ...ANSWER, job_id: 'j1' });
	const merged = await mergeSeveral('song', ['s1'], 's3');
	expect(post).toHaveBeenLastCalledWith('/songs/merge', { body: { songs: ['s1'], into: 's3' } });
	expect(begunWords(merged)).toEqual([
		'Merging into low tide. Open ',
		place('Activity', '/settings/tasks?show=now'),
		' to follow it.'
	]);
});
