/* Add to group, from the menu on a guest's row: the groups to choose from with the guest's own
 * ticked, a new one made by typing its name, and what is said when a write is refused. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import Users from './Users.svelte';
import { ApiError } from '$lib/api/client';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	show: vi.fn(),
	fetchGroups: vi.fn(),
	fetchGroup: vi.fn(),
	createGroup: vi.fn(),
	addToGroup: vi.fn(),
	takeOutOfGroup: vi.fn(),
	nothing: () => {}
}));

vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));
vi.mock('$lib/shell/session.svelte', () => ({
	session: { viewer: { id: 'u1', username: 'ada', role: 'admin' }, isAdmin: true, load: vi.fn() }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/library/guest-groups', async (original) => ({
	...(await original<typeof import('$lib/library/guest-groups')>()),
	fetchGroups: mocks.fetchGroups,
	fetchGroup: mocks.fetchGroup,
	createGroup: mocks.createGroup,
	addToGroup: mocks.addToGroup,
	takeOutOfGroup: mocks.takeOutOfGroup
}));
/* The list of groups under the guests has test files of its own. */
vi.mock('./GuestGroups.svelte', () => ({ default: mocks.nothing }));
vi.mock('./GuestRules.svelte', () => ({ default: mocks.nothing }));

const WREN = { id: 'u2', username: 'wren', role: 'guest', disabled: false, signed_in: 0 };
const HERON = { ...WREN, id: 'u3', username: 'heron' };

/* Who is in each group, by the group's id. */
let held: Record<string, { name: string; members: string[] }>;
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const sheet = () => document.querySelector<HTMLElement>('.pick-sheet');
const rows = () => [...document.querySelectorAll<HTMLElement>('.pick-sheet .rows button')];
const finish = () => document.querySelector<HTMLButtonElement>('.pick-sheet .confirm')!;
const ticked = () =>
	rows()
		.filter((one) => one.getAttribute('aria-pressed') === 'true')
		.map((one) => words(one.querySelector('.name')!));
const said = () => mocks.show.mock.calls.map(([message]) => message);

async function settle() {
	for (let round = 0; round < 10; round += 1) await tick();
	flushSync();
}

/** Open the menu on one guest's row and press Add to group. */
async function ask(username = 'wren') {
	host.querySelector<HTMLElement>(`[aria-label="More for ${username}"]`)?.click();
	const item = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
			(one) => words(one) === 'Add to group'
		);
		if (!found) throw new Error('the menu has no Add to group');
		return found;
	});
	item.click();
	await settle();
}

async function press(name: string) {
	rows()
		.find((one) => words(one.querySelector('.name')!) === name)!
		.click();
	await settle();
}

async function type(text: string) {
	const box = sheet()!.querySelector('input')!;
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

beforeEach(async () => {
	held = {
		g1: { name: 'Friends', members: ['u2', 'u3'] },
		g2: { name: 'Night swimmers', members: ['u3'] },
		g3: { name: 'Quiet', members: [] }
	};
	mocks.get.mockResolvedValue([WREN, HERON]);
	mocks.fetchGroups.mockImplementation(async () =>
		Object.entries(held).map(([id, one]) => ({
			id,
			name: one.name,
			members: one.members.length,
			things: 0
		}))
	);
	mocks.fetchGroup.mockImplementation(async (id: string) => ({
		id,
		name: held[id].name,
		members: held[id].members.map((user_id) => ({ user_id, username: user_id }))
	}));
	mocks.createGroup.mockImplementation(async (name: string) => ({ id: 'made', name }));
	mocks.addToGroup.mockResolvedValue({});
	mocks.takeOutOfGroup.mockResolvedValue({});
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Users, { target: host });
	await settle();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('adding a guest to a group from their row', () => {
	it('offers every group, with the ones the guest is in ticked', async () => {
		await ask();
		expect(sheet()!.textContent).toContain('Add wren to a group');
		expect(rows().map((one) => words(one.querySelector('.name')!))).toEqual([
			'Friends',
			'Night swimmers',
			'Quiet'
		]);
		expect(ticked()).toEqual(['Friends']);
		expect(finish().disabled).toBe(true);
	});

	it('puts the guest in each group ticked, and says which', async () => {
		await ask();
		await press('Night swimmers');
		expect(words(finish())).toBe('Add to group');
		await press('Quiet');
		expect(words(finish())).toBe('Add to 2 groups');
		finish().click();
		await settle();
		expect(mocks.addToGroup.mock.calls).toEqual([
			['g2', ['u2']],
			['g3', ['u2']]
		]);
		expect(mocks.takeOutOfGroup).not.toHaveBeenCalled();
		expect(said()).toEqual(['wren was added to Night swimmers and Quiet']);
	});

	it('takes the guest out of a group whose tick is cleared', async () => {
		await ask('heron');
		expect(ticked()).toEqual(['Friends', 'Night swimmers']);
		await press('Friends');
		expect(words(finish())).toBe('Remove from group');
		await press('Night swimmers');
		expect(words(finish())).toBe('Remove from 2 groups');
		await press('Night swimmers');
		await press('Quiet');
		expect(words(finish())).toBe('Save');
		finish().click();
		await settle();
		expect(mocks.addToGroup.mock.calls).toEqual([['g3', ['u3']]]);
		expect(mocks.takeOutOfGroup.mock.calls).toEqual([['g1', 'u3']]);
		expect(said().sort()).toEqual(['heron was added to Quiet', 'heron was removed from Friends']);
	});

	it('creates a group by the name typed, with the guest in it', async () => {
		held = {};
		await ask();
		expect(sheet()!.textContent).toContain('No groups yet. Enter a name to create one.');
		expect(sheet()!.querySelector('input')!.maxLength).toBe(60);
		await type('Allotment');
		sheet()!.querySelector<HTMLButtonElement>('.make')!.click();
		await settle();
		expect(mocks.createGroup).toHaveBeenCalledWith('Allotment');
		expect(mocks.addToGroup.mock.calls).toEqual([['made', ['u2']]]);
		expect(said()).toEqual(['wren was added to Allotment']);
	});

	it('says what landed and what did not when a write is refused', async () => {
		mocks.addToGroup.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('down'));
		await ask();
		await press('Night swimmers');
		await press('Quiet');
		finish().click();
		await settle();
		expect(said()).toEqual([
			"Sift couldn't add that guest to the group",
			'wren was added to Night swimmers'
		]);
	});

	it('opens nothing and says so when the groups cannot be read', async () => {
		mocks.fetchGroups.mockRejectedValue(new ApiError(500, 'down'));
		await ask();
		expect(sheet()).toBeNull();
		expect(said()).toEqual(["Sift couldn't load the groups. Try again."]);
	});

	it('opens on the guest asked about last', async () => {
		let answer = (): void => {};
		mocks.fetchGroups.mockImplementationOnce(
			() => new Promise((resolve) => (answer = () => resolve([])))
		);
		await ask('wren');
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="menuitem"]')).toBeNull();
		});
		await ask('heron');
		answer();
		await settle();
		expect(sheet()!.textContent).toContain('Add heron to a group');
		expect(rows()).toHaveLength(3);
	});
});
