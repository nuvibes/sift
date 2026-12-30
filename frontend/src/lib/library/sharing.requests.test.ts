// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the sharing and hiding panels say about a thing, and what each of their controls sends. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	beatenBy,
	breadthOf,
	canUnhide,
	fetchGrants,
	fetchSources,
	fetchUsers,
	fetchVaultSources,
	hiddenLabel,
	includesSitesWithin,
	put,
	putAll,
	revoke,
	sourceHref,
	panelOf,
	sourceLabel,
	subjectOf,
	unhide,
	type Grant,
	type GrantSource,
	type ShareableType,
	type ShareTarget,
	type VaultSource
} from './sharing';
import { putGroup } from './guest-groups';

const target = (type: ShareableType, label: string, id: string | null = 'x1'): ShareTarget => ({
	type,
	id,
	label
});

const source = (over: Partial<GrantSource>): GrantSource =>
	({
		here: false,
		source_type: 'tag',
		source_name: 'beach',
		effect: 'share',
		...over
	}) as GrantSource;

const hidden = (type: ShareableType, id: string | null = 'x1'): VaultSource =>
	({ here: false, source_type: type, source_id: id, source_name: 'Ada Byron' }) as VaultSource;

beforeEach(() => {
	for (const verb of ['get', 'put', 'post', 'patch'] as const) {
		vi.spyOn(api, verb).mockResolvedValue([] as never);
	}
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('the words', () => {
	it('names one thing, and counts several', () => {
		expect(subjectOf([target('item', 'clip.mp4')])).toBe('clip.mp4');
		expect(subjectOf([target('person', 'a'), target('person', 'b')])).toBe('2 people');
		expect(subjectOf([])).toBe('0 files');
	});

	it('says where a decision was made', () => {
		expect(sourceLabel(source({ here: true }), 'photo_set')).toEqual({
			lead: 'on this Photo Set itself',
			name: null
		});
		expect(sourceLabel(source({}))).toEqual({ lead: 'by the tag', name: 'beach' });
		expect(hiddenLabel(hidden('person'))).toEqual({ lead: 'by the person', name: 'Ada Byron' });
		expect(hiddenLabel({ ...hidden('item'), here: true })).toEqual({
			lead: 'on this file itself',
			name: null
		});
	});

	it('says which folder a file left where Sift kept its restrict or its hide', () => {
		const from = { kind: 'folder', id: 'f1', name: 'tide' } as const;
		expect(sourceLabel(source({ here: true, effect: 'restrict', carried: from }))).toEqual({
			lead: 'on this file itself, kept by Sift when the file left the folder',
			name: 'tide',
			place: { type: 'folder', id: 'f1' }
		});
		const gone = { kind: 'root', id: null, name: 'Harbor' } as const;
		expect(hiddenLabel({ ...hidden('item'), here: true, carried: gone })).toEqual({
			lead: 'on this file itself, kept by Sift when the file left the library folder',
			name: 'Harbor',
			place: { type: 'root', id: null }
		});
		const unnamed = { kind: null, id: null, name: null };
		expect(hiddenLabel({ ...hidden('item'), here: true, carried: unnamed }).lead).toBe(
			'on this file itself, kept by Sift when the file left a hidden folder'
		);
		// A restrict somebody made on the file is theirs, and is told as before.
		expect(sourceLabel(source({ here: true, carried: null })).lead).toBe('on this file itself');
	});

	it('puts the nearest decision first', () => {
		const near = (['global', 'collection', 'item', 'root', 'folder'] as const)
			.map((source_type) => source({ source_type }))
			.sort((a, b) => breadthOf(a) - breadthOf(b))
			.map((one) => one.source_type);
		expect(near).toEqual(['item', 'folder', 'root', 'collection', 'global']);
	});

	it('says what beat a decision that is not in force', () => {
		expect(beatenBy(source({ effect: 'share' }))).toBe(
			'Has no effect, because Restricted always overrides Shared'
		);
		expect(beatenBy(source({ effect: 'restrict' }))).toContain('files outside this restriction');
	});

	it('counts the Sites within one, and says nothing for none', () => {
		expect(includesSitesWithin(0)).toBeNull();
		expect(includesSitesWithin(1)).toBe('Includes the 1 Site within it');
		expect(includesSitesWithin(3)).toBe('Includes the 3 Sites within it');
	});

	it.each([
		['person', '/people/x1'],
		['collection', '/collections/x1'],
		['site', '/sites/x1'],
		['photo_set', '/photo-sets/x1'],
		['song', '/songs/x1'],
		['tag', '/browse?tag=x1'],
		['folder', '/browse?folders=x1'],
		// Named by the library's id, and Browse opens a folder by the folder's own.
		['root', null]
	] as const)('leads to a %s at %s', (type, href) => {
		expect(sourceHref(type, 'x1')).toBe(href);
		expect(sourceHref(type, null)).toBeNull();
	});
});

describe('what the panel asks', () => {
	it('asks about the thing it is open on, and leaves the id out for everything', async () => {
		await fetchUsers();
		await fetchSources(target('tag', 'beach'));
		await fetchVaultSources(target('tag', 'beach'));
		expect(vi.mocked(api.get).mock.calls).toEqual([
			['/sharing/users'],
			['/sharing/sources', { query: { object_type: 'tag', object_id: 'x1' } }],
			['/sharing/hidden-by', { query: { object_type: 'tag', object_id: 'x1' } }]
		]);
	});

	it('reads every thing asked about in one turn in one request, each thing once', async () => {
		const beach = { grants: [{ id: 'g1' }], groups: [] };
		const all = { grants: [], groups: [{ group_id: 'c1' }] };
		vi.mocked(api.post).mockResolvedValue([beach, all] as never);

		const read = await Promise.all([
			fetchGrants(target('tag', 'beach')),
			fetchGrants(target('global', 'everything', null)),
			panelOf(target('tag', 'beach'))
		]);

		expect(read).toEqual([beach.grants, all.grants, beach]);
		expect(vi.mocked(api.post).mock.calls).toEqual([
			[
				'/sharing/on',
				{
					body: {
						things: [
							{ object_type: 'tag', object_id: 'x1' },
							{ object_type: 'global', object_id: null }
						]
					}
				}
			]
		]);
	});

	it('fails every read of a request that failed', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('refused'));
		await expect(fetchGrants(target('tag', 'beach'))).rejects.toThrow('refused');
	});

	it('takes one grant back from one user', async () => {
		await revoke(target('tag', 'beach'), 'u1', 'restrict');
		expect(api.post).toHaveBeenCalledWith('/sharing/revoke', {
			body: { object_type: 'tag', object_id: 'x1', subject_user_id: 'u1', effect: 'restrict' }
		});
	});
});

describe('a selection', () => {
	const many = (count: number) =>
		Array.from({ length: count }, (_, at) => target('folder', `f${at}`, `f${at}`));
	const held = (effect: Grant['effect']): Grant => ({
		subject_user_id: 'u1',
		username: 'sam',
		effect,
		created_at: 0,
		direct: true,
		through: []
	});
	const folder = (id: string) => ({ object_type: 'folder', object_id: id });

	it('is restricted in one request, and in pages past what one may name', async () => {
		await putAll(many(18), 'u1', 'restricted', []);
		expect(vi.mocked(api.put).mock.calls).toEqual([
			[
				'/sharing/selection',
				{
					body: {
						things: many(18).map((one) => folder(one.label)),
						subject_user_id: 'u1',
						effect: 'restrict'
					}
				}
			]
		]);

		vi.mocked(api.put).mockClear();
		await putAll(many(501), 'u1', 'shared', []);
		const pages = vi.mocked(api.put).mock.calls.map(([, options]) => {
			const { things, effect } = options?.body as { things: unknown[]; effect: string };
			return [things.length, effect];
		});
		expect(pages).toEqual([
			[500, 'share'],
			[1, 'share']
		]);
	});

	it('is taken back only from the things that hold it', async () => {
		await putAll(many(4), 'u1', 'private', [[held('share')], [], [held('share')]]);
		expect(vi.mocked(api.post).mock.calls).toEqual([
			[
				'/sharing/selection/revoke',
				{ body: { things: [folder('f0'), folder('f2')], subject_user_id: 'u1', effect: 'share' } }
			]
		]);

		vi.mocked(api.post).mockClear();
		await putAll(many(2), 'u1', 'private', [[held('share')], [held('restrict')]]);
		const sent = vi.mocked(api.post).mock.calls.map(([, options]) => options?.body);
		expect(sent).toEqual([
			{ things: [folder('f0')], subject_user_id: 'u1', effect: 'share' },
			{ things: [folder('f1')], subject_user_id: 'u1', effect: 'restrict' }
		]);
	});
});

describe('Unhide', () => {
	it.each([
		['item', '/assets/x1/vault'],
		['folder', '/folders/x1/vault'],
		['collection', '/collections/x1/vault'],
		['tag', '/tags/x1/vault'],
		['site', '/sites/x1/vault'],
		['photo_set', '/photo-sets/x1/vault'],
		['song', '/songs/x1/vault']
	] as const)('brings a %s back through its own address', async (type, address) => {
		await unhide(hidden(type));
		expect(api.put).toHaveBeenCalledWith(address, { body: { vault: false } });
	});

	it('brings a library folder back, and a person with the name they have', async () => {
		await unhide(hidden('root'));
		expect(api.patch).toHaveBeenCalledWith('/library/roots/x1', { body: { vault: false } });
		await unhide(hidden('person'));
		expect(api.put).toHaveBeenCalledWith('/people/x1', {
			body: { name: 'Ada Byron', vault: false }
		});
	});

	it('is not offered, and refuses, where there is nothing to unhide', async () => {
		expect(canUnhide(hidden('tag'))).toBe(true);
		expect(canUnhide(hidden('tag', null))).toBe(false);
		await expect(unhide(hidden('tag', null))).rejects.toThrow();
		await expect(unhide(hidden('global'))).rejects.toThrow();
		expect(api.put).not.toHaveBeenCalled();
	});
});

describe('a large change', () => {
	const held = (effect: Grant['effect']): Grant => ({
		subject_user_id: 'u1',
		username: 'sam',
		effect,
		created_at: 0,
		direct: true,
		through: []
	});
	const folder = target('folder', 'dunes');

	it('says a task finishes it, whichever request was handed to one', async () => {
		const handed = { job_id: 'j1' } as never;
		const done = { job_id: null } as never;
		vi.mocked(api.post).mockResolvedValue(done).mockResolvedValueOnce(handed);
		vi.mocked(api.put).mockResolvedValue(done).mockResolvedValueOnce(handed);
		const both = [held('share'), held('restrict')];

		expect(await put(folder, 'u1', 'private', both)).toBe(true);
		expect(await put(folder, 'u1', 'private', both)).toBe(false);
		expect(await put(folder, 'u1', 'restricted', [])).toBe(true);
		expect(await put(folder, 'u1', 'restricted', [])).toBe(false);

		vi.mocked(api.post).mockResolvedValueOnce(handed);
		const each = [[held('share')], [held('restrict')]];
		expect(await putAll([folder, folder], 'u1', 'private', each)).toBe(true);
		expect(await putAll([folder, folder], 'u1', 'private', each)).toBe(false);

		const group = { group_id: 'g1', name: 'Harbor crew', effect: 'share', members: 2 } as const;
		vi.mocked(api.post).mockResolvedValueOnce(handed);
		expect(await putGroup(folder, 'g1', 'private', [group])).toBe(true);
		expect(await putGroup(folder, 'g1', 'restricted', [])).toBe(false);
	});
});
