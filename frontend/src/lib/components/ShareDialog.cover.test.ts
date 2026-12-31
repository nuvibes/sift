/* The sharing panel when a read or a write is refused, when it is closed without Apply, and what a
 * group's choice not yet applied does to a guest's row. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import ShareDialog from './ShareDialog.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { GroupGrant, GuestGroup } from '$lib/library/guest-groups';
import type { Grant, ShareableUser, ShareTarget, VaultSource } from '$lib/library/sharing';

const mocks = vi.hoisted(() => ({
	fetchUsers: vi.fn(),
	fetchGrants: vi.fn(),
	fetchSources: vi.fn(),
	fetchVaultSources: vi.fn(),
	unhide: vi.fn(),
	put: vi.fn(),
	fetchGroups: vi.fn(),
	fetchGroupGrants: vi.fn(),
	putGroup: vi.fn(),
	putGroupAll: vi.fn(),
	loadCounts: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/library/sharing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/sharing')>()),
	fetchUsers: mocks.fetchUsers,
	fetchGrants: mocks.fetchGrants,
	fetchSources: mocks.fetchSources,
	fetchVaultSources: mocks.fetchVaultSources,
	unhide: mocks.unhide,
	put: mocks.put
}));
vi.mock('$lib/library/guest-groups', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/guest-groups')>()),
	fetchGroups: mocks.fetchGroups,
	fetchGroupGrants: mocks.fetchGroupGrants,
	putGroup: mocks.putGroup,
	putGroupAll: mocks.putGroupAll
}));
vi.mock('$lib/entity/related.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/related.svelte')>()),
	loadCounts: mocks.loadCounts
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const GUEST: ShareableUser = { id: 'u2', username: 'quillmoss', role: 'guest', disabled: false };
const FILE: ShareTarget = { type: 'item', id: 'a1', label: 'marram.mp4' };
const GROUP: GuestGroup = { id: 'g1', name: 'dune walkers', members: 1, things: 1, only: null };
const GIVEN: GroupGrant = { group_id: 'g1', name: 'dune walkers', effect: 'share', members: 1 };

interface Shown {
	open: boolean;
	targets: ShareTarget[];
	onapplied?: () => void;
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.fetchUsers.mockResolvedValue([GUEST]);
	mocks.fetchGrants.mockResolvedValue([]);
	mocks.fetchSources.mockResolvedValue([]);
	mocks.fetchVaultSources.mockResolvedValue([]);
	mocks.fetchGroups.mockResolvedValue([]);
	mocks.fetchGroupGrants.mockResolvedValue([]);
	mocks.loadCounts.mockResolvedValue({});
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) {
		await tick();
		flushSync();
	}
}

async function shown(over: Partial<Shown> = {}): Promise<Shown> {
	const props = reactiveProps<Shown>({ open: true, targets: [FILE], ...over });
	drawn = mount(ShareDialog, { target: host, props }) as Record<string, unknown>;
	await settle();
	return props;
}

const panel = () => document.querySelector<HTMLElement>('.share-sheet');
const rows = () => [...(panel()?.querySelectorAll<HTMLElement>('.row') ?? [])];
const standing = (row: HTMLElement | undefined) => words(row?.querySelector('.standing'));

async function press(inside: Element | null | undefined, label: string) {
	const found = [...(inside?.querySelectorAll<HTMLButtonElement>('button') ?? [])].find((one) =>
		words(one).startsWith(label)
	);
	expect(found, `no button says ${label}`).toBeTruthy();
	found?.click();
	await settle();
}

it('says the guests could not be loaded, and draws them once it is opened again', async () => {
	mocks.fetchGrants.mockRejectedValueOnce(new Error('refused'));
	const props = await shown();

	expect(panel()?.textContent).toContain(
		"Sift couldn't load your guests. Close this panel and open it again."
	);
	expect(rows()).toHaveLength(0);

	props.open = false;
	await settle();
	props.open = true;
	await settle();
	expect(panel()?.textContent).not.toContain("couldn't be loaded");
	expect(rows()).toHaveLength(1);
});

describe('the Sites within a Site', () => {
	it('keeps the number of the Site it is open on when an earlier answer comes late', async () => {
		let late = (_counts: { sites_within: number }) => {};
		mocks.loadCounts.mockImplementation((_kind: string, id: string) =>
			id === 's1' ? new Promise((done) => (late = done)) : Promise.resolve({ sites_within: 2 })
		);
		const props = await shown({ targets: [{ type: 'site', id: 's1', label: 'one' }] });
		props.targets = [{ type: 'site', id: 's2', label: 'two' }];
		await settle();
		expect(words(panel()?.querySelector('.reaches'))).toContain('Includes the 2 Sites within it');

		late({ sites_within: 7 });
		await settle();

		expect(words(panel()?.querySelector('.reaches'))).toContain('Includes the 2 Sites within it');
	});
});

describe('a group whose choice is not applied yet', () => {
	/** The guest holds the file by a share of their own and by the group's. */
	const BOTH: Grant = {
		subject_user_id: 'u2',
		username: 'quillmoss',
		effect: 'share',
		created_at: 0,
		direct: true,
		through: [{ group_id: 'g1', name: 'dune walkers' }]
	};

	beforeEach(() => {
		mocks.fetchGrants.mockResolvedValue([BOTH]);
		mocks.fetchGroups.mockResolvedValue([GROUP]);
		mocks.fetchGroupGrants.mockResolvedValue([GIVEN]);
	});

	it('restricts the guest in it once their own share is taken off', async () => {
		await shown();
		const [group, guest] = rows();
		expect(standing(guest)).toBe('Shared');

		await press(group, 'Restrict');
		expect(standing(group)).toBe('Restricted');
		await press(guest, 'Share');

		expect(standing(guest)).toBe('Restricted');
	});

	it('reaches the guest no more once the group is no longer shared with', async () => {
		await shown();
		const [group, guest] = rows();

		await press(group, 'Share');
		expect(standing(group)).toBe('Not shared');
		await press(guest, 'Share');

		expect(standing(guest)).toBe('Not shared');
	});

	it('is written for the group as a restriction on Apply', async () => {
		await shown();
		await press(rows()[0], 'Restrict');
		await press(panel(), 'Apply (1)');

		expect(mocks.putGroup.mock.calls).toEqual([[FILE, 'g1', 'restricted', [GIVEN]]]);
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('is written once for a selection, with what each file holds', async () => {
		const files = [FILE, { ...FILE, id: 'a2' }, { ...FILE, id: 'a3' }];
		await shown({ targets: files });
		await press(rows()[0], 'Restrict');
		await press(panel(), 'Apply (1)');

		const held = [[GIVEN], [GIVEN], [GIVEN]];
		expect(mocks.putGroupAll.mock.calls).toEqual([[files, 'g1', 'restricted', held]]);
		expect(mocks.putGroup).not.toHaveBeenCalled();
	});
});

describe('a refusal', () => {
	it('says the thing could not be unhidden, and keeps its line', async () => {
		const folder: VaultSource = {
			source_type: 'folder',
			source_id: 'd1',
			source_name: 'marram',
			here: false
		};
		mocks.fetchVaultSources.mockResolvedValue([folder]);
		mocks.unhide.mockRejectedValue(new Error('refused'));
		await shown();

		await press(panel(), 'Unhide');

		expect(mocks.unhide).toHaveBeenCalledWith(folder);
		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't unhide what you chose", { tone: 'error', failure: expect.anything() }]
		]);
		expect(words(panel()?.querySelector('.hidden-by'))).toContain('marram');
	});

	it('keeps the panel open with the choice still made when Apply is refused', async () => {
		const onapplied = vi.fn();
		mocks.put.mockRejectedValueOnce(new Error('refused'));
		const props = await shown({ onapplied });
		await press(rows()[0], 'Share');

		await press(panel(), 'Apply (1)');

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't save your sharing changes", { tone: 'error', failure: expect.anything() }]
		]);
		expect(props.open).toBe(true);
		expect(onapplied).not.toHaveBeenCalled();
		expect(standing(rows()[0])).toBe('Shared');

		await press(panel(), 'Apply (1)');
		expect(mocks.put).toHaveBeenCalledTimes(2);
		expect(props.open).toBe(false);
		expect(onapplied).toHaveBeenCalledTimes(1);
	});
});

it('writes nothing on Escape, and has forgotten the choices when it is opened again', async () => {
	mocks.fetchGroups.mockResolvedValue([GROUP]);
	const props = await shown();
	await press(rows()[0], 'Restrict');
	await press(rows()[1], 'Share');
	expect(panel()?.textContent).toContain('Apply (2)');

	(panel() ?? document.body).dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
	);
	await vi.waitFor(() => expect(props.open).toBe(false));
	await settle();
	expect(mocks.put).not.toHaveBeenCalled();
	expect(mocks.putGroup).not.toHaveBeenCalled();

	props.open = true;
	await settle();
	expect(rows().map(standing)).toEqual(['Not shared', 'Not shared']);
	expect(panel()?.textContent).not.toContain('Apply (');
});
