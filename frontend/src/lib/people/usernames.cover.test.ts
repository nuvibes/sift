// SPDX-License-Identifier: AGPL-3.0-or-later
/* Saying who a username belongs to. */
import { beforeEach, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get: vi.fn(), post } }));

import { usernames } from './usernames.svelte';

beforeEach(() => {
	post.mockReset().mockResolvedValue({ id: 'n1', person_id: 'p1' });
});

it('gives it to somebody there already, as another name of theirs unless told not to', async () => {
	expect(await usernames.attach('n1', { personId: 'p1' })).toMatchObject({ person_id: 'p1' });
	await usernames.attach('n1', { personId: 'p1', asAlias: false });
	expect(post.mock.calls).toEqual([
		['/usernames/n1/person', { body: { person_id: 'p1', as_alias: true } }],
		['/usernames/n1/person', { body: { person_id: 'p1', as_alias: false } }]
	]);
});

it('gives it to somebody new, by the name typed', async () => {
	await usernames.attach('n1', { newPersonName: 'wren' });
	expect(post).toHaveBeenCalledWith('/usernames/n1/person', {
		body: { new_person_name: 'wren', as_alias: true }
	});
});
