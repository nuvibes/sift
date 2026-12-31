/*
 * Settings > Users > Groups of guests: the groups with how many guests each holds, a row opened on
 * who is in it and who could be added, a long list a few at a time, and a removal that says what
 * it takes away.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';

import GuestGroups from './GuestGroups.svelte';
import { ApiError } from '$lib/api/client';
import { groupsSaid, guestsSaid, removalSaid } from '$lib/library/guest-groups';

const mocks = vi.hoisted(() => ({
	fetchGroups: vi.fn(),
	fetchGroup: vi.fn(),
	fetchGroupThings: vi.fn(),
	createGroup: vi.fn(),
	renameGroup: vi.fn(),
	removeGroup: vi.fn(),
	addToGroup: vi.fn(),
	takeOutOfGroup: vi.fn()
}));

vi.mock('$lib/library/guest-groups', async () => {
	const actual = await vi.importActual<typeof import('$lib/library/guest-groups')>(
		'$lib/library/guest-groups'
	);
	return { ...actual, ...mocks };
});
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const GUESTS = Array.from({ length: 9 }, (_, at) => ({ id: `u${at}`, username: `guest ${at}` }));

const TAG = { kind: 'tag', id: 't1', name: 'evening swim', place: null, effect: 'share' };
const WITHHELD = { kind: 'person', id: null, name: null, place: null, effect: 'restrict' };
const HELD: Record<string, unknown> = {
	things: {
		total: 2,
		items: [
			{ ...TAG, guest: null },
			{ ...WITHHELD, guest: null }
		]
	},
	losing: { total: 1, items: [{ ...TAG, guest: 'guest 0' }] }
};

function detail(members: number, extra: Record<string, unknown> = {}) {
	return {
		id: 'g1',
		name: 'Friends',
		things: 3,
		members: GUESTS.slice(0, members).map((one) => ({ user_id: one.id, username: one.username })),
		losing_guests: 2,
		losing_things: 3,
		...extra
	};
}

let host: HTMLElement;

async function settle() {
	for (let turn = 0; turn < 5; turn += 1) {
		flushSync();
		await tick();
	}
}

async function draw(groups: unknown[], found: unknown = detail(2)) {
	mocks.fetchGroups.mockResolvedValue(groups);
	mocks.fetchGroup.mockResolvedValue(found);
	mocks.fetchGroupThings.mockImplementation(async (_id: string, which: string) => HELD[which]);
	host = document.createElement('div');
	document.body.append(host);
	mount(GuestGroups, { target: host, props: { guests: GUESTS } });
	await settle();
}

function button(label: string, within: ParentNode = document): HTMLButtonElement | undefined {
	return [...within.querySelectorAll('button')].find(
		(one) => one.textContent?.includes(label) || one.getAttribute('aria-label') === label
	);
}

function names(within: Element | null | undefined): string[] {
	return [...(within?.querySelectorAll('.name') ?? [])].map((one) => one.textContent ?? '');
}

async function openRow() {
	button('Show more: Friends')?.click();
	await settle();
}

afterEach(() => {
	host?.remove();
	document.querySelectorAll('[role="alertdialog"], [role="dialog"]').forEach((one) => one.remove());
	vi.clearAllMocks();
});

describe('groups of guests on the Users pane', () => {
	it('says there are none yet, under the heading and the field that creates one', async () => {
		await draw([]);
		const text = host.textContent ?? '';
		expect(text).toContain('Groups of guests');
		expect(text).toContain('Group name');
		expect(text).toContain('No groups yet.');
		// Pressed with no name typed, it says what is missing and creates nothing.
		button('Create group')?.click();
		await settle();
		expect(host.textContent).toContain('Type a name for the group.');
		expect(mocks.createGroup).not.toHaveBeenCalled();
	});

	it('lists each group with how many guests it holds and what it was given', async () => {
		await draw([
			{ id: 'g1', name: 'Friends', members: 2, things: 3 },
			{ id: 'g2', name: 'Family', members: 1, things: 0 }
		]);
		const text = (host.textContent ?? '').replace(/\s+/g, ' ');
		expect(text).toContain('Friends 3 things shared or restricted');
		expect(text).toContain('2 guests');
		expect(text).toContain("Family You haven't shared anything with this group yet");
		expect(text).toContain('1 guest');
		expect(text.indexOf('Friends')).toBeLessThan(text.indexOf('Family'));
	});

	it('names the one thing a group was given as a link, and counts one it may not name', async () => {
		await draw([
			{ id: 'g1', name: 'Friends', members: 2, things: 1, only: { ...TAG, guest: null } },
			{ id: 'g2', name: 'Family', members: 1, things: 1, only: { ...WITHHELD, guest: null } }
		]);
		const text = (host.textContent ?? '').replace(/\s+/g, ' ');
		expect(text).toContain('Shared: evening swim');
		expect(text).toContain('Family 1 thing shared or restricted');
		const link = [...host.querySelectorAll('a')].find((one) => one.textContent === 'evening swim');
		expect(link?.getAttribute('href')).toContain('t1');
	});

	it('lists what an opened group was given, one it may not name by its kind alone', async () => {
		await draw([{ id: 'g1', name: 'Friends', members: 2, things: 3 }]);
		await openRow();
		expect(mocks.fetchGroupThings).toHaveBeenCalledWith('g1', 'things', 50, 0);
		const rows = [...host.querySelectorAll('.thing')].map((one) =>
			(one.textContent ?? '').replace(/\s+/g, ' ').trim()
		);
		expect(rows).toEqual(['evening swim Shared', 'A Person Restricted']);
		expect(host.querySelectorAll('.thing a')).toHaveLength(1);
	});

	it('shows which guest loses which thing from the question itself', async () => {
		await draw([{ id: 'g1', name: 'Friends', members: 2, things: 3 }]);
		await openRow();
		[...host.querySelectorAll('button')]
			.filter((one) => one.textContent?.includes('Delete group'))
			.at(-1)
			?.click();
		await settle();
		const asked = document.querySelector('[role="alertdialog"], [role="dialog"]');
		expect(mocks.fetchGroupThings).not.toHaveBeenCalledWith('g1', 'losing', 50, 0);
		button('Show which', asked ?? document)?.click();
		await settle();
		expect(mocks.fetchGroupThings).toHaveBeenCalledWith('g1', 'losing', 50, 0);
		expect((asked?.querySelector('.thing')?.textContent ?? '').replace(/\s+/g, ' ').trim()).toBe(
			'evening swim Lost by guest 0'
		);
	});

	it('opens a group on who is in it and who could be added, and takes one out', async () => {
		await draw([{ id: 'g1', name: 'Friends', members: 2, things: 3 }]);
		await openRow();
		expect(mocks.fetchGroup).toHaveBeenCalledWith('g1');
		const text = (host.textContent ?? '').replace(/\s+/g, ' ');
		expect(text.indexOf('In this group')).toBeLessThan(text.indexOf('Add a guest'));
		expect(button('Remove guest 0 from Friends')).toBeTruthy();
		expect(button('Add guest 2 to Friends')).toBeTruthy();
		expect(button('Add guest 0 to Friends')).toBeUndefined();
		mocks.takeOutOfGroup.mockResolvedValue(detail(1));
		button('Remove guest 1 from Friends')?.click();
		await settle();
		expect(mocks.takeOutOfGroup).toHaveBeenCalledWith('g1', 'u1');
		expect(button('Remove guest 1 from Friends')).toBeUndefined();
		expect(button('Add guest 1 to Friends')).toBeTruthy();
		mocks.addToGroup.mockResolvedValue(detail(2));
		button('Add guest 1 to Friends')?.click();
		await settle();
		expect(mocks.addToGroup).toHaveBeenCalledWith('g1', ['u1']);
	});

	it('draws a long list a few at a time, with Show more and never the whole list', async () => {
		await draw([{ id: 'g1', name: 'Friends', members: 0, things: 0 }], detail(0));
		await openRow();
		expect(host.textContent).toContain('No guests are in this group yet.');
		const adding = () =>
			[...host.querySelectorAll('button')].filter((one) =>
				(one.getAttribute('aria-label') ?? '').startsWith('Add guest')
			).length;
		expect(adding()).toBe(5);
		expect(host.textContent).toContain('5 of 9 guests');
		button('Show 4 more')?.click();
		await settle();
		expect(adding()).toBe(9);
		expect(button('Show fewer')).toBeTruthy();
	});

	it('asks before removing a group, saying only what its guests would lose', async () => {
		await draw([{ id: 'g1', name: 'Friends', members: 2, things: 3 }]);
		await openRow();
		button('Delete group', host)?.click();
		await settle();
		const text = (document.body.textContent ?? '').replace(/\s+/g, ' ');
		expect(text).toContain('Delete Friends?');
		expect(text).toContain('Its guests lose access to anything you only shared with the group.');
		expect(mocks.removeGroup).not.toHaveBeenCalled();
	});

	it('says where the task is when deleting a group leaves many files to one', async () => {
		const { toasts } = await import('$lib/shell/toasts.svelte');
		await draw([{ id: 'g1', name: 'Friends', members: 2, things: 3 }]);
		mocks.removeGroup.mockResolvedValue({ job_id: 'j1' });
		await openRow();
		button('Delete group', host)?.click();
		await settle();
		// The question's own button, drawn after the row's.
		[...document.body.querySelectorAll('button')]
			.filter((one) => one.textContent?.includes('Delete group'))
			.at(-1)
			?.click();
		await settle();
		const said = vi.mocked(toasts.show).mock.calls.at(-1)?.[0];
		expect(said).toEqual([
			{ text: 'Deleted the group Friends' },
			{ text: '. ' },
			expect.objectContaining({ href: '/settings/tasks?show=now' }),
			{ text: ' shows the task.' }
		]);
	});

	it('says a name is taken on the field, and creates nothing twice', async () => {
		await draw([]);
		mocks.createGroup.mockRejectedValue(new ApiError(409, 'taken'));
		const field = host.querySelector('input');
		expect(field).toBeTruthy();
		if (field) {
			field.value = 'Friends';
			field.dispatchEvent(new Event('input', { bubbles: true }));
		}
		await settle();
		button('Create group')?.click();
		await settle();
		expect(mocks.createGroup).toHaveBeenCalledWith('Friends');
		expect(host.textContent).toContain('You already have a group with that name.');
		// Another name typed: what the last one was refused for is no longer said.
		if (field) {
			field.value = 'Family';
			field.dispatchEvent(new Event('input', { bubbles: true }));
		}
		await settle();
		expect(host.textContent).not.toContain('You already have a group with that name.');
	});

	it('says the counts in words a person reads', () => {
		expect(guestsSaid(1)).toBe('1 guest');
		expect(guestsSaid(2)).toBe('2 guests');
		expect(groupsSaid(['Friends'])).toBe('Friends');
		expect(groupsSaid(['Friends', 'Family', 'Work'])).toBe('Friends, Family and Work');
		expect(removalSaid({ losing_guests: 1, losing_things: 1 })).toBe(
			"1 guest loses access to 1 shared thing immediately. This doesn't affect anything you shared with a guest directly."
		);
		expect(removalSaid({ losing_guests: 0, losing_things: 0 })).toBe(
			"No guests lose access to anything. This doesn't affect anything you shared with a guest directly."
		);
	});
});
