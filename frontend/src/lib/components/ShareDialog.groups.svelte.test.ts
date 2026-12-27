/*
 * The sharing panel with groups of guests in it: the groups under one heading and the
 * guests under another of the same weight, a guest's row says when they hold the thing through a group, and taking a
 * guest's own share off while a group still gives it says so and offers the press that does.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';

import ShareDialog from './ShareDialog.svelte';
import InSettings from './ShareDialogInSettingsProbe.test.svelte';
import type { Grant, GrantSource, ShareableUser, ShareTarget } from '$lib/library/sharing';
import type { GroupGrant, GuestGroup } from '$lib/library/guest-groups';
import { toasts } from '$lib/shell/toasts.svelte';

const mocks = vi.hoisted(() => ({
	fetchUsers: vi.fn(),
	fetchGrants: vi.fn(),
	fetchSources: vi.fn(),
	put: vi.fn(),
	fetchGroups: vi.fn(),
	fetchGroupGrants: vi.fn(),
	putGroup: vi.fn()
}));

vi.mock('$lib/library/sharing', async () => {
	const actual =
		await vi.importActual<typeof import('$lib/library/sharing')>('$lib/library/sharing');
	return {
		...actual,
		fetchUsers: mocks.fetchUsers,
		fetchGrants: mocks.fetchGrants,
		fetchSources: mocks.fetchSources,
		fetchVaultSources: async () => [],
		put: mocks.put
	};
});
vi.mock('$lib/library/guest-groups', async () => {
	const actual = await vi.importActual<typeof import('$lib/library/guest-groups')>(
		'$lib/library/guest-groups'
	);
	return {
		...actual,
		fetchGroups: mocks.fetchGroups,
		fetchGroupGrants: mocks.fetchGroupGrants,
		putGroup: mocks.putGroup
	};
});
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const SAM: ShareableUser = { id: 'u2', username: 'sam', role: 'guest', disabled: false };
const LEE: ShareableUser = { id: 'u3', username: 'lee', role: 'guest', disabled: false };
const TARGET: ShareTarget = { type: 'tag', id: 't1', label: 'beach' };
const FRIENDS: GuestGroup = { id: 'g1', name: 'Friends', members: 2, things: 1, only: null };
const FAMILY: GuestGroup = { id: 'g2', name: 'Family', members: 1, things: 0, only: null };
const GIVEN: GroupGrant = { group_id: 'g1', name: 'Friends', effect: 'share', members: 2 };
const THROUGH = [{ group_id: 'g1', name: 'Friends' }];

function grant(user: ShareableUser, direct: boolean, through = THROUGH): Grant {
	return {
		subject_user_id: user.id,
		username: user.username,
		effect: 'share',
		created_at: 0,
		direct,
		through
	};
}

function here(user: ShareableUser): GrantSource {
	return {
		subject_user_id: user.id,
		username: user.username,
		effect: 'share',
		source_type: 'tag',
		source_id: 't1',
		source_name: null,
		here: true,
		decides: true
	};
}

let host: HTMLElement;

async function open(grants: Grant[], held: GroupGrant[] = [GIVEN], groups = [FRIENDS, FAMILY]) {
	answer(grants, held, groups);
	mount(ShareDialog, { target: host, props: { open: true, targets: [TARGET] } });
	await settled();
}

function answer(grants: Grant[], held: GroupGrant[], groups: GuestGroup[]) {
	mocks.fetchUsers.mockResolvedValue([SAM, LEE]);
	mocks.fetchGrants.mockResolvedValue(grants);
	mocks.fetchSources.mockResolvedValue(grants.map((one) => here(one === grants[0] ? SAM : LEE)));
	mocks.fetchGroups.mockResolvedValue(groups);
	mocks.fetchGroupGrants.mockResolvedValue(held);
	mocks.put.mockResolvedValue(undefined);
	mocks.putGroup.mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
}

async function settled() {
	for (let turn = 0; turn < 4; turn += 1) {
		flushSync();
		await tick();
	}
}

function rows(): HTMLElement[] {
	return [...document.querySelectorAll<HTMLElement>('.share-sheet .row')];
}

function said(row: HTMLElement | undefined): string {
	return (row?.querySelector('.who')?.textContent ?? '').replace(/\s+/g, ' ').trim();
}

/** Each heading in the list of rows, with its rank and the names on the rows under it. */
function sections(): [string, string, string[]][] {
	const found: [string, string, string[]][] = [];
	for (const one of document.querySelectorAll('.share-sheet .rows-box :is(h2, h3, h4, .row)')) {
		if (one.classList.contains('row')) {
			found.at(-1)?.[2].push(one.querySelector('.name')?.textContent ?? '');
		} else found.push([one.tagName, one.textContent?.trim() ?? '', []]);
	}
	return found;
}

function lit(row: HTMLElement | undefined): string[] {
	return [...(row?.querySelectorAll('.choices button[aria-pressed="true"]') ?? [])].map((one) =>
		one.classList.contains('restrict') ? 'Restrict' : 'Share'
	);
}

async function press(inside: Element | undefined, label: string) {
	const found = [...(inside?.querySelectorAll('button') ?? [])].find((one) =>
		one.textContent?.includes(label)
	);
	expect(found, `no button says ${label}`).toBeTruthy();
	found?.click();
	await tick();
	flushSync();
}

afterEach(() => {
	host?.remove();
	document.querySelectorAll('.share-sheet').forEach((one) => one.remove());
	vi.clearAllMocks();
});

describe('groups of guests on the sharing panel', () => {
	it('lists the groups under their heading, then the guests under theirs', async () => {
		await open([grant(SAM, false)]);
		expect(rows().map((row) => row.querySelector('.name')?.textContent)).toEqual([
			'Friends',
			'Family',
			'sam',
			'lee'
		]);
		expect(rows().map((row) => row.querySelector('.kind')?.textContent)).toEqual([
			'Group of 2 guests',
			'Group of 1 guest',
			undefined,
			undefined
		]);
		expect(sections()).toEqual([
			['H3', 'Groups', ['Friends', 'Family']],
			['H3', 'Guests', ['sam', 'lee']]
		]);
		expect(
			[...document.querySelectorAll('.share-sheet ul.rows')].map((one) =>
				one.getAttribute('aria-label')
			)
		).toEqual(['Groups', 'Guests']);
		expect(lit(rows()[0])).toEqual(['Share']);
		expect(lit(rows()[1])).toEqual([]);
	});

	it('says a guest holds the thing through a group, and lights no button of their own', async () => {
		await open([grant(SAM, false)]);
		const sam = rows()[2];
		expect(said(sam)).toBe(['sam', 'Shared', 'through Friends'].join(' '));
		expect(lit(sam)).toEqual([]);
		expect(said(sam)).not.toContain('itself');
		// A guest nothing reaches says nothing of the group.
		expect(said(rows()[3])).toBe('lee Not shared');
	});

	it('shares with a group on Apply, as one write for the group', async () => {
		await open([], []);
		await press(rows()[1], 'Share');
		expect(mocks.putGroup).not.toHaveBeenCalled();
		await press(document.querySelector('.share-sheet') ?? undefined, 'Apply (1)');
		await tick();
		expect(mocks.putGroup).toHaveBeenCalledWith(TARGET, 'g2', 'shared', []);
		expect(mocks.put).not.toHaveBeenCalled();
		await tick();
		expect(vi.mocked(toasts.show).mock.calls.at(-1)?.[0]).toEqual([
			{ text: 'Sharing of ' },
			{ text: TARGET.label, kind: 'tag', id: TARGET.id },
			{ text: ' changed for ' },
			{ text: 'Family', kind: 'guest_group', id: 'g2', href: '/settings/users#users.groups' }
		]);
	});

	it("says a guest's own share taken off still reaches them, and offers the press that ends it", async () => {
		await open([grant(SAM, true)]);
		const sam = rows()[2];
		expect(lit(sam)).toEqual(['Share']);
		expect(said(sam)).toBe(['sam', 'Shared', 'on this tag itself through Friends'].join(' '));
		expect(sam.querySelector('.still')).toBeNull();
		await press(sam.querySelector('.choices') ?? undefined, 'Share');
		const still = rows()[2].querySelector('.still');
		expect((still?.textContent ?? '').replace(/\s+/g, ' ').trim()).toBe(
			'sam still sees this through the group Friends. To stop that, remove sam from the group in User Management, or stop sharing with the whole group. Stop sharing with Friends'
		);
		// The word beside the name is still the truth: the group gives it.
		expect(rows()[2].querySelector('.standing')?.textContent?.trim()).toBe('Shared');
		await press(still ?? undefined, 'Stop sharing with Friends');
		expect(rows()[2].querySelector('.still')).toBeNull();
		// Both choices staged: the word says what Apply will leave.
		expect(rows()[2].querySelector('.standing')?.textContent?.trim()).toBe('Not shared');
		expect(lit(rows()[0])).toEqual([]);
		await press(document.querySelector('.share-sheet') ?? undefined, 'Apply (2)');
		await tick();
		await tick();
		expect(mocks.putGroup).toHaveBeenCalledWith(TARGET, 'g1', 'private', [GIVEN]);
		// Their own grant alone is taken back: the row a group gives is the group's to take.
		expect(mocks.put).toHaveBeenCalledWith(TARGET, 'u2', 'private', [grant(SAM, true)]);
	});

	it('takes nothing back from a guest who holds the thing through a group alone', async () => {
		await open([grant(SAM, false)]);
		await press(rows()[2].querySelector('.choices') ?? undefined, 'Share');
		await press(document.querySelector('.share-sheet') ?? undefined, 'Apply (1)');
		await tick();
		// Pressed unlit, Share is a share of their own.
		expect(mocks.put).toHaveBeenCalledWith(TARGET, 'u2', 'shared', []);
	});

	it('draws the guests with no heading where there are no groups', async () => {
		await open([grant(SAM, true, [])], [], []);
		expect(rows().map((row) => row.querySelector('.name')?.textContent)).toEqual(['sam', 'lee']);
		expect(document.querySelector('.share-sheet .kind')).toBeNull();
		expect(sections()).toEqual([]);
	});

	it('offers no settings path beside a heading when a settings pane opened it', async () => {
		answer([], [], [FRIENDS]);
		mount(InSettings, { target: host, props: { targets: [TARGET] } });
		await settled();
		expect(sections().map(([, heading]) => heading)).toEqual(['Groups', 'Guests']);
		expect(document.querySelector('.share-sheet .path-copy')).toBeNull();
	});

	it('says so when the groups cannot be read, and still draws the guests', async () => {
		mocks.fetchGroups.mockRejectedValue(new Error('no'));
		mocks.fetchUsers.mockResolvedValue([SAM]);
		mocks.fetchGrants.mockResolvedValue([]);
		mocks.fetchSources.mockResolvedValue([]);
		mocks.fetchGroupGrants.mockResolvedValue([]);
		host = document.createElement('div');
		document.body.append(host);
		mount(ShareDialog, { target: host, props: { open: true, targets: [TARGET] } });
		for (let turn = 0; turn < 4; turn += 1) {
			flushSync();
			await tick();
		}
		const text = document.querySelector('.share-sheet')?.textContent ?? '';
		expect(text).toContain("The groups couldn't be loaded.");
		expect(sections().map(([, heading]) => heading)).toEqual(['Groups', 'Guests']);
		expect(text).toContain('sam');
	});
});
