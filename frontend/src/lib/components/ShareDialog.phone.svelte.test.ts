/*
 * The sharing sheet on a phone: every guest and every group is the row a wide window draws, with
 * the same two presses, Share and Restrict; what reaches a guest from elsewhere stands under it,
 * and the help is folded away.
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
/** The row of one guest or group, found by the name it draws. */
const line = (name: string) =>
	[...panel().querySelectorAll<HTMLElement>('li.row')].find(
		(one) => words(one.querySelector('.name') ?? document.createElement('i')) === name
	)!;
const answers = (name: string) => line(name).querySelector<HTMLElement>('.choices')!;
const row = (name: string) => words(line(name));
const lit = (name: string) =>
	[...answers(name).querySelectorAll('[aria-pressed="true"]')].map((one) => words(one)).join(' ');
const marked = (name: string, how: string) =>
	[...answers(name).querySelectorAll(`.${how}`)].map((one) => words(one));
const reached = (name: string) => marked(name, 'reached');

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
	it('offers Share and Restrict as two buttons, as a wide window does, the one set here pressed', async () => {
		await open({ grants: [[grant()]], sources: [source()], groups: [FRIENDS] });
		const pair = [...answers('sam').children];
		expect(pair.map((one) => one.tagName)).toEqual(['BUTTON', 'BUTTON']);
		expect(pair.map((one) => words(one))).toEqual(['Share', 'Restrict']);
		expect(pair.map((one) => one.getAttribute('aria-pressed'))).toEqual(['true', 'false']);
		expect(pair[1].classList.contains('restrict')).toBe(true);
		// The glyphs a wide window draws: the group for Share, the bar for Restrict.
		expect(pair.map((one) => one.querySelector('.icon, [data-icon], svg') !== null)).toEqual([
			true,
			true
		]);
		// No third answer and no segmented control: taking a choice back is pressing it again.
		expect(panel().querySelector('[role="radiogroup"]')).toBeNull();
		expect(row('sam')).toContain('Shared');
		expect(lit('lee')).toBe('');
		expect(row('lee')).toContain("This guest can't see anything because their sign-in is off");
		// A group's presses say who they are for, as a wide window's do.
		expect([...answers('Friends').children].map((one) => one.getAttribute('aria-label'))).toEqual([
			'Share with Friends',
			'Restrict for Friends'
		]);
	});

	it('draws the rows a wide window draws, press for press', async () => {
		const given = { grants: [[grant()]], sources: [source()], groups: [FRIENDS], held: [[GIVEN]] };
		await open(given);
		const onAPhone = [...panel().querySelectorAll('li.row')].map((one) => one.outerHTML);
		await unmount(drawn!, { outro: false });
		document.body.innerHTML = '';
		phoneWidth.yes = false;
		drawn = mount(ShareDialog, { target: document.body, props: { open: true, targets: [TAG] } });
		await settled();
		expect([...panel().querySelectorAll('li.row')].map((one) => one.outerHTML)).toEqual(onAPhone);
	});

	it('writes what was chosen on Apply, and nothing for a choice taken back', async () => {
		await open({ groups: [FRIENDS] });
		await press(answers('sam'), 'Restrict');
		await press(answers('Friends'), 'Share');
		expect(row('Friends')).toContain('2 guests');
		await press(answers('lee'), 'Share');
		await press(answers('lee'), 'Share');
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
		await press(answers('sam'), 'Share');
		expect(lit('sam')).toBe('');
		expect(reached('sam')).toEqual(['Share']);
		expect(row('sam')).toContain('sam still sees this through the group Friends');
		await press(line('sam'), 'Stop sharing with Friends');
		expect(lit('Friends')).toBe('');
		expect(reached('sam')).toEqual([]);
	});

	it('marks an answer that something else outranks, and the one that reaches from there', async () => {
		await open({
			grants: [[grant()]],
			sources: [
				source({ decides: false }),
				source({ effect: 'restrict', source_id: 't9', source_name: 'surf', here: false })
			]
		});
		expect(lit('sam')).toBe('');
		expect(marked('sam', 'beaten')).toEqual(['Share']);
		expect(reached('sam')).toEqual(['Restrict']);
	});

	it('presses neither where the things picked differ', async () => {
		await open({
			targets: [TAG, OTHER],
			grants: [[grant()], []],
			groups: [FRIENDS],
			held: [[GIVEN], []]
		});
		expect(lit('sam')).toBe('');
		expect(row('sam')).toContain('Mixed');
		expect(lit('Friends')).toBe('');
		expect(row('Friends')).toContain('2 guests');
		expect(row('Friends')).toContain('Mixed');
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
		expect(words(panel())).toContain("Sift couldn't load your groups.");
	});
});
