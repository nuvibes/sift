// SPDX-License-Identifier: AGPL-3.0-or-later
/* Creating, renaming, filling and deleting a group of guests: what each sends, and what is said
 * when one is refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import GuestGroups from './GuestGroups.svelte';
import { GROUPS } from './Users.search';

const GUESTS = [
	{ id: 'u1', username: 'wren' },
	{ id: 'u2', username: 'odo' }
];
const FRIENDS = { id: 'g1', name: 'Friends', members: 1, things: 0 };
const detail = (over: object = {}) => ({
	id: 'g1',
	name: 'Friends',
	things: 0,
	members: [{ user_id: 'u1', username: 'wren' }],
	losing_guests: 0,
	losing_things: 0,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let groups: object[];

beforeEach(() => {
	show.mockReset();
	groups = [FRIENDS];
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/sharing/groups' ? groups : detail()) as never);
	vi.spyOn(api, 'post').mockResolvedValue({ ...FRIENDS, id: 'g2', name: 'Family' } as never);
	vi.spyOn(api, 'put').mockResolvedValue(detail({ name: 'Family' }) as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(GuestGroups, { target: host, props: { guests: GUESTS } });
	await settle();
}

async function press(label: string, within = 'button'): Promise<void> {
	const found = [...document.querySelectorAll<HTMLButtonElement>(within)].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

const boxes = () => [...host.querySelectorAll<HTMLInputElement>('input[type="text"]')];

async function type(box: HTMLInputElement, text: string): Promise<void> {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

const openRow = () => press('Show more: Friends');

describe('creating a group', () => {
	it('asks for a name before it asks the server', async () => {
		await draw();
		await press(GROUPS.create);
		expect(words(host)).toContain(GROUPS.nameNeeded);
		expect(api.post).not.toHaveBeenCalled();
		await type(boxes()[0], 'F');
		expect(words(host)).not.toContain(GROUPS.nameNeeded);
	});

	it('creates it, empties the field and opens the new group', async () => {
		await draw();
		await type(boxes()[0], ' Family ');
		groups = [FRIENDS, { ...FRIENDS, id: 'g2', name: 'Family' }];
		await press(GROUPS.create);
		expect(api.post).toHaveBeenCalledWith('/sharing/groups', { body: { name: 'Family' } });
		expect(api.get).toHaveBeenLastCalledWith('/sharing/groups/g2');
		expect(boxes()[0].value).toBe('');
		expect(words(host)).toContain(GROUPS.inIt);
	});

	it('says so on the field when it could not', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('no'));
		await draw();
		await type(boxes()[0], 'Family');
		await press(GROUPS.create);
		expect(words(host)).toContain(GROUPS.notCreated);
	});
});

describe('renaming a group', () => {
	it('sends the new name, and nothing for the one it has', async () => {
		await draw();
		await openRow();
		expect(boxes()[1].value).toBe('Friends');
		await press(GROUPS.rename);
		expect(api.put).not.toHaveBeenCalled();

		await type(boxes()[1], ' Family ');
		await press(GROUPS.rename);
		expect(api.put).toHaveBeenCalledWith('/sharing/groups/g1', { body: { name: 'Family' } });
	});

	it('says what was wrong with the name', async () => {
		await draw();
		await openRow();
		await type(boxes()[1], '  ');
		await press(GROUPS.rename);
		expect(words(host)).toContain(GROUPS.nameNeeded);

		vi.mocked(api.put).mockRejectedValue(new ApiError(409, 'taken', 'taken'));
		await type(boxes()[1], 'Family');
		await press(GROUPS.rename);
		expect(words(host)).toContain(GROUPS.nameTaken);

		vi.mocked(api.put).mockRejectedValue(new Error('no'));
		await type(boxes()[1], 'Other');
		await press(GROUPS.rename);
		expect(words(host)).toContain(GROUPS.notRenamed);
	});
});

describe('who is in it', () => {
	it('adds one guest, draws the answer, and tells the rest of the app', async () => {
		vi.mocked(api.put).mockResolvedValue(
			detail({
				members: GUESTS.map((one) => ({ user_id: one.id, username: one.username }))
			}) as never
		);
		await draw();
		await openRow();
		const before = libraryChanges.generation;
		await press('Add odo to Friends');
		expect(vi.mocked(api.put).mock.calls[0][0]).toBe('/sharing/groups/g1/members');
		expect(words(host)).toContain(GROUPS.everyone);
		expect(libraryChanges.generation).toBeGreaterThan(before);
	});

	it('says when one could not be added or taken out, and changes nothing', async () => {
		vi.mocked(api.put).mockRejectedValue(new Error('no'));
		vi.mocked(api.del).mockRejectedValue(new Error('no'));
		await draw();
		await openRow();
		await press('Add odo to Friends');
		await press('Remove wren from Friends');
		expect(show.mock.calls).toEqual([
			["Sift couldn't add that guest to the group", { tone: 'error', failure: expect.anything() }],
			[
				"Sift couldn't remove that guest from the group",
				{ tone: 'error', failure: expect.anything() }
			]
		]);
		expect(words(host)).toContain('wren');
	});

	it("says the server's own sentence where a refusal has one", async () => {
		const said = 'Too many requests. Try again in a moment.';
		vi.mocked(api.put).mockRejectedValue(new ApiError(429, said, said, undefined, false, true));
		await draw();
		await openRow();
		await press('Add odo to Friends');
		expect(show.mock.calls).toEqual([[said, { tone: 'error', failure: expect.anything() }]]);
	});
});

describe('a group', () => {
	it('is deleted after the question, and its row closes', async () => {
		await draw();
		await openRow();
		await press(GROUPS.remove);
		expect(api.del).not.toHaveBeenCalled();
		groups = [];
		await press(GROUPS.remove, '[role="alertdialog"] button, [role="dialog"] button');
		expect(api.del).toHaveBeenCalledWith('/sharing/groups/g1');
		expect(show).toHaveBeenCalledWith('Deleted the group Friends', { tone: 'success' });
		expect(words(host)).toContain(GROUPS.none);
	});

	it('closes on a second press, and when it could not be read', async () => {
		await draw();
		await openRow();
		expect(words(host)).toContain(GROUPS.inIt);
		await press('Show less: Friends');
		expect(words(host)).not.toContain(GROUPS.inIt);

		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		await openRow();
		expect(words(host)).not.toContain(GROUPS.inIt);
	});

	it('is read again when sharing moves elsewhere', async () => {
		await draw();
		await openRow();
		vi.mocked(api.get).mockClear();
		libraryChanges.changed();
		await settle();
		await vi.waitFor(() =>
			expect(vi.mocked(api.get).mock.calls.map(([path]) => path)).toEqual([
				'/sharing/groups',
				'/sharing/groups/g1'
			])
		);
	});
});

it('says when the groups could not be read', async () => {
	vi.mocked(api.get).mockRejectedValue(new Error('no'));
	await draw();
	expect(words(host)).toContain(GROUPS.notLoaded);
	expect(words(host)).not.toContain(GROUPS.none);
});
