/* What each press about a group of guests asks the server, and which of a thing's grants it reads
 * and writes. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	addToGroup,
	fetchGroupGrants,
	fetchGroupThings,
	groupReadingOf,
	putGroup,
	takeOutOfGroup,
	type GroupGrant
} from './guest-groups';
import type { ShareTarget } from './sharing';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn(), del: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: mocks
}));

const TAG: ShareTarget = { type: 'tag', id: 't1', label: 'marram' };

const held = (group_id: string, effect: GroupGrant['effect']): GroupGrant => ({
	group_id,
	name: group_id,
	effect,
	members: 2
});

afterEach(() => vi.resetAllMocks());

describe('changing what a group holds', () => {
	it('shares or restricts with one write that names the group, the thing and the word', async () => {
		await putGroup(TAG, 'g1', 'shared', []);
		await putGroup(TAG, 'g1', 'restricted', []);

		const body = { group_id: 'g1', object_type: 'tag', object_id: 't1' };
		expect(mocks.put.mock.calls).toEqual([
			['/sharing/groups/grants', { body: { ...body, effect: 'share' } }],
			['/sharing/groups/grants', { body: { ...body, effect: 'restrict' } }]
		]);
		expect(mocks.post).not.toHaveBeenCalled();
	});

	it("takes back each grant of that group's own, and none of another's", async () => {
		await putGroup(TAG, 'g1', 'private', [
			held('g1', 'share'),
			held('g2', 'share'),
			held('g1', 'restrict')
		]);

		const body = { group_id: 'g1', object_type: 'tag', object_id: 't1' };
		expect(mocks.post.mock.calls).toEqual([
			['/sharing/groups/grants/revoke', { body: { ...body, effect: 'share' } }],
			['/sharing/groups/grants/revoke', { body: { ...body, effect: 'restrict' } }]
		]);
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('stops at the first refusal, and hands it on', async () => {
		mocks.post.mockRejectedValueOnce(new Error('refused'));

		await expect(
			putGroup(TAG, 'g1', 'private', [held('g1', 'share'), held('g1', 'restrict')])
		).rejects.toThrow('refused');
		expect(mocks.post).toHaveBeenCalledTimes(1);
	});
});

describe('reading a group', () => {
	it('asks for one page of what it was given, or of what would be lost', async () => {
		mocks.get.mockResolvedValue({ items: [], total: 0 });

		await fetchGroupThings('a/b', 'things', 20, 40);
		await fetchGroupThings('g1', 'losing', 5, 0);

		expect(mocks.get.mock.calls).toEqual([
			['/sharing/groups/a%2Fb/things', { query: { limit: 20, offset: 40 } }],
			['/sharing/groups/g1/losing', { query: { limit: 5, offset: 0 } }]
		]);
	});

	it('answers the groups that hold one thing, and names no id for everything', async () => {
		mocks.post.mockResolvedValue([{ grants: [], groups: [held('g1', 'share')] }]);

		expect(await fetchGroupGrants(TAG)).toEqual([held('g1', 'share')]);
		await fetchGroupGrants({ type: 'global', id: null, label: 'everything' });

		expect(mocks.post.mock.calls).toEqual([
			['/sharing/on', { body: { things: [{ object_type: 'tag', object_id: 't1' }] } }],
			['/sharing/on', { body: { things: [{ object_type: 'global', object_id: null }] } }]
		]);
	});

	it('is Restricted by one restriction whatever else it holds, and Mixed where things differ', () => {
		const both = [held('g1', 'share'), held('g1', 'restrict')];
		expect(groupReadingOf([both], 'g1')).toBe('restricted');
		expect(groupReadingOf([both, [held('g1', 'share')]], 'g1')).toBe('mixed');
		expect(groupReadingOf([[held('g2', 'share')], []], 'g1')).toBe('private');
	});
});

it('adds several guests at once and takes them out one at a time', async () => {
	await addToGroup('g1', ['u1', 'u2']);
	await takeOutOfGroup('g1', 'u/1');

	expect(mocks.put.mock.calls).toEqual([
		['/sharing/groups/g1/members', { body: { user_ids: ['u1', 'u2'] } }]
	]);
	expect(mocks.del.mock.calls).toEqual([['/sharing/groups/g1/members/u%2F1']]);
});
