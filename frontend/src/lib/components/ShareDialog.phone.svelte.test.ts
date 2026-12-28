/*
 * The sharing sheet on a phone: every guest and every group is one row with three answers, what
 * reaches a guest from elsewhere stands under it, and the help is folded away.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { GroupGrant, GuestGroup } from '$lib/library/guest-groups';
import type { Grant, GrantSource, ShareableUser, ShareTarget } from '$lib/library/sharing';
import ShareDialog from './ShareDialog.svelte';

const mocks = vi.hoisted(() => ({
	fetchUsers: vi.fn(),
	fetchGrants: vi.fn(),
	fetchSources: vi.fn(),
	put: vi.fn(),
	fetchGroups: vi.fn(),
	fetchGroupGrants: vi.fn(),
	putGroup: vi.fn()
}));
vi.mock('$lib/library/sharing', async (actual) => ({
	...(await actual<typeof import('$lib/library/sharing')>()),
	fetchUsers: mocks.fetchUsers,
	fetchGrants: mocks.fetchGrants,
	fetchSources: mocks.fetchSources,
	fetchVaultSources: async () => [],
	put: mocks.put
}));
vi.mock('$lib/library/guest-groups', async (actual) => ({
	...(await actual<typeof import('$lib/library/guest-groups')>()),
	fetchGroups: mocks.fetchGroups,
	fetchGroupGrants: mocks.fetchGroupGrants,
	putGroup: mocks.putGroup
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const SAM: ShareableUser = { id: 'u2', username: 'sam', role: 'guest', disabled: false };
const LEE: ShareableUser = { id: 'u3', username: 'lee', role: 'guest', disabled: true };
const TAG: ShareTarget = { type: 'tag', id: 't1', label: 'beach' };
const OTHER: ShareTarget = { type: 'tag', id: 't2', label: 'sea' };
const FRIENDS: GuestGroup = { id: 'g1', name: 'Friends', members: 2, things: 1, only: null };
const GIVEN: GroupGrant = { group_id: 'g1', name: 'Friends', effect: 'share', members: 2 };

const grant = (more: Partial<Grant> = {}): Grant => ({
	subject_user_id: 'u2',
	username: 'sam',
	effect: 'share',
	created_at: 0,
	direct: true,
	through: [],
	...more
});
const source = (more: Partial<GrantSource> = {}): GrantSource => ({
	subject_user_id: 'u2',
	username: 'sam',
	effect: 'share',
	source_type: 'tag',
	source_id: 't1',
	source_name: null,
	here: true,
	decides: true,
	...more
});

interface Given {
	grants?: Grant[][];
	sources?: GrantSource[];
	groups?: GuestGroup[];
	held?: GroupGrant[][];
	targets?: ShareTarget[];
}

let drawn: ReturnType<typeof mount> | undefined;

async function settled(): Promise<void> {
	for (let turn = 0; turn < 5; turn += 1) {
		flushSync();
		await tick();
	}
}

async function open({ grants = [[]], sources = [], groups = [], held = [[]], ...rest }: Given) {
	const targets = rest.targets ?? [TAG];
	const nth = (target: ShareTarget) => targets.findIndex((one) => one.id === target.id);
	mocks.fetchUsers.mockResolvedValue([SAM, LEE]);
	mocks.fetchGrants.mockImplementation(async (target: ShareTarget) => grants[nth(target)] ?? []);
	mocks.fetchSources.mockResolvedValue(sources);
	mocks.fetchGroups.mockResolvedValue(groups);
	mocks.fetchGroupGrants.mockImplementation(async (one: ShareTarget) => held[nth(one)] ?? []);
	phoneWidth.yes = true;
	drawn = mount(ShareDialog, { target: document.body, props: { open: true, targets } });
	await settled();
}

const panel = () => document.querySelector<HTMLElement>('.share-sheet')!;
const answers = (name: string) =>
	panel().querySelector<HTMLElement>(`[role="radiogroup"][aria-label="Sharing for ${name}"]`)!;
const row = (name: string) => words(answers(name).closest('li')!);
const lit = (name: string) =>
	words(answers(name).querySelector('[aria-checked="true"]') ?? document.createElement('i'));
const reached = (name: string) =>
	[...answers(name).querySelectorAll('.reached')].map((one) => words(one));

async function press(inside: HTMLElement, said: string): Promise<void> {
	const found = [...inside.querySelectorAll('button')].find((one) => words(one) === said);
	expect(found, `nothing says ${said}`).toBeTruthy();
	found!.click();
	await settled();
}

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

describe('the sharing sheet on a phone', () => {
	it('offers three answers on one row, the one set here lit', async () => {
		await open({ grants: [[grant()]], sources: [source()] });
		const said = [...answers('sam').querySelectorAll('button')].map((one) => words(one));
		expect(said).toEqual(['Not shared', 'Shared', 'Restricted']);
		expect(lit('sam')).toBe('Shared');
		expect(row('sam')).toBe('sam Not sharedSharedRestricted');
		expect(lit('lee')).toBe('Not shared');
		expect(row('lee')).toContain("This guest's sign-in is turned off");
	});

	it('writes what was chosen on Apply, and nothing for a choice taken back', async () => {
		await open({ groups: [FRIENDS] });
		await press(answers('sam'), 'Restricted');
		await press(answers('Friends'), 'Shared');
		expect(row('Friends')).toContain('2 guests');
		await press(answers('lee'), 'Shared');
		await press(answers('lee'), 'Not shared');
		expect(mocks.put).not.toHaveBeenCalled();
		await press(panel().querySelector<HTMLElement>('.sheet-foot')!, 'Apply (2)');
		expect(mocks.putGroup).toHaveBeenCalledExactlyOnceWith(TAG, 'g1', 'shared', []);
		expect(mocks.put).toHaveBeenCalledExactlyOnceWith(TAG, 'u2', 'restricted', []);
	});

	it('says what reaches a guest from elsewhere, and offers the press that ends it', async () => {
		const through = [{ group_id: 'g1', name: 'Friends' }];
		await open({
			grants: [[grant({ through })]],
			sources: [source()],
			groups: [FRIENDS],
			held: [[GIVEN]]
		});
		expect(row('sam')).toContain('through Friends');
		await press(answers('sam'), 'Not shared');
		expect(reached('sam')).toEqual(['Shared']);
		expect(row('sam')).toContain('sam still sees this through the group Friends');
		await press(answers('sam').closest('li')!, 'Stop sharing with Friends');
		expect(lit('Friends')).toBe('Not shared');
		expect(reached('sam')).toEqual([]);
	});

	it('greys an answer that something else outranks', async () => {
		await open({
			grants: [[grant()]],
			sources: [
				source({ decides: false }),
				source({ effect: 'restrict', source_id: 't9', source_name: 'surf', here: false })
			]
		});
		expect(lit('sam')).toBe('Shared');
		expect(answers('sam').classList.contains('outranked')).toBe(true);
		expect(reached('sam')).toEqual(['Restricted']);
	});

	it('lights none of the three where the things picked differ', async () => {
		await open({
			targets: [TAG, OTHER],
			grants: [[grant()], []],
			groups: [FRIENDS],
			held: [[GIVEN], []]
		});
		expect(lit('sam')).toBe('');
		expect(row('sam')).toContain('Mixed');
		expect(lit('Friends')).toBe('');
		expect(row('Friends')).toContain('2 guests, Mixed');
	});

	it('folds the help away once, and scrolls as one with the buttons under it', async () => {
		await open({});
		const more = panel().querySelectorAll('details');
		expect(more).toHaveLength(1);
		expect(more[0].open).toBe(false);
		expect(more[0].querySelectorAll('p')).toHaveLength(3);
		expect(panel().querySelectorAll('[data-scroll-area-viewport]')).toHaveLength(1);
		expect(panel().querySelector('.sheet-scroll .buttons')).toBeNull();
	});

	it('says so where the groups cannot be read', async () => {
		mocks.fetchGroups.mockReset();
		await open({});
		expect(panel().querySelector('[aria-label="Groups"]')).toBeNull();
		await unmount(drawn!, { outro: false });
		document.body.innerHTML = '';
		mocks.fetchGroups.mockRejectedValue(new Error('no'));
		drawn = mount(ShareDialog, { target: document.body, props: { open: true, targets: [TAG] } });
		await settled();
		expect(words(panel())).toContain("The groups couldn't be loaded.");
	});
});
