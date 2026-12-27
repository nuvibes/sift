// SPDX-License-Identifier: AGPL-3.0-or-later
/* An answer about one group that lands once another is open: the open row keeps its own guests,
 * name and Delete. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import GuestGroups from './GuestGroups.svelte';
import { GROUPS } from './Users.search';

const row = (id: string, name: string) => ({ id, name, members: 1, things: 0 });
const full = (id: string, name: string, who: string) => ({
	...row(id, name),
	members: [{ user_id: who, username: who }],
	losing_guests: 0,
	losing_things: 0
});
const FRIENDS = full('g1', 'Friends', 'wren');
const FAMILY = full('g2', 'Family', 'odo');

interface Out {
	land: (answer: unknown) => void;
	refuse: (why: Error) => void;
}

let drawn: Record<string, unknown> | undefined;
let out: Record<string, Out>;

function waiting(path: string): Promise<unknown> {
	return new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
		out[path] = { land, refuse };
	});
}

beforeEach(() => {
	show.mockReset();
	out = {};
	vi.spyOn(api, 'get').mockImplementation(((path: string) =>
		path === '/sharing/groups'
			? Promise.resolve([row('g1', 'Friends'), row('g2', 'Family')])
			: waiting(path)) as never);
	for (const verb of ['put', 'post', 'del'] as const) {
		vi.spyOn(api, verb).mockImplementation(((path: string) => waiting(`${verb} ${path}`)) as never);
	}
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

async function press(label: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

async function land(path: string, answer: unknown): Promise<void> {
	out[path].land(answer);
	await settle();
}

async function draw(): Promise<void> {
	drawn = mount(GuestGroups, { target: document.body, props: { guests: [] } });
	await settle();
}

async function friendsThenFamily(during: () => Promise<void>): Promise<void> {
	await draw();
	await press('Show more: Friends');
	await land('/sharing/groups/g1', FRIENDS);
	await during();
	await press('Show more: Family');
	await land('/sharing/groups/g2', FAMILY);
}

const inside = () =>
	[...document.querySelectorAll('button[aria-label^="Remove "]')].map((one) =>
		one.getAttribute('aria-label')
	);

/* The open group's name box is the last on the page; the first creates a group. */
const nameBox = () =>
	[...document.querySelectorAll<HTMLInputElement>('input[type="text"]')].at(-1)!;

async function renameTo(name: string): Promise<void> {
	nameBox().value = name;
	nameBox().dispatchEvent(new Event('input', { bubbles: true }));
	await press(GROUPS.rename);
}

it('draws the open group, whichever answer comes last', async () => {
	await draw();
	await press('Show more: Friends');
	await press('Show more: Family');
	await land('/sharing/groups/g2', FAMILY);
	await land('/sharing/groups/g1', FRIENDS);
	expect(inside()).toEqual(['Remove odo from Family']);
	expect(nameBox().value).toBe('Family');
});

it("does not shut the open group over the last one's failure", async () => {
	await draw();
	await press('Show more: Friends');
	await press('Show more: Family');
	await land('/sharing/groups/g2', FAMILY);
	out['/sharing/groups/g1'].refuse(new Error('no'));
	await settle();
	expect(inside()).toEqual(['Remove odo from Family']);
});

it('keeps the open group when a guest taken out of the last one is answered', async () => {
	await friendsThenFamily(() => press('Remove wren from Friends'));
	const [path] = Object.keys(out).filter((one) => /^(del|post|put) /.test(one));
	await land(path, { ...FRIENDS, members: [] });
	expect(inside()).toEqual(['Remove odo from Family']);
});

it('keeps the open group when a new name for the last one is answered', async () => {
	await friendsThenFamily(() => renameTo('Pals'));
	const [path] = Object.keys(out).filter((one) => /^(del|post|put) /.test(one));
	await land(path, { ...FRIENDS, name: 'Pals' });
	expect(inside()).toEqual(['Remove odo from Family']);
});

it('says a name was refused in a toast once its group is shut, not under the open one', async () => {
	await friendsThenFamily(() => renameTo('Pals'));
	const [path] = Object.keys(out).filter((one) => /^(del|post|put) /.test(one));
	out[path].refuse(new ApiError(409, 'taken'));
	await settle();
	expect(show).toHaveBeenCalledWith(GROUPS.nameTaken, {
		tone: 'error',
		failure: expect.anything()
	});
	expect(words(document.body)).not.toContain(GROUPS.nameTaken);
});

async function type(name: string): Promise<void> {
	nameBox().value = name;
	nameBox().dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

async function bell(): Promise<void> {
	libraryChanges.changed();
	await settle();
}

it('keeps a half-typed new name when the open group is read again', async () => {
	await draw();
	await press('Show more: Friends');
	await land('/sharing/groups/g1', FRIENDS);
	await type('Pal');
	await bell();
	await land('/sharing/groups/g1', FRIENDS);
	expect(nameBox().value).toBe('Pal');
	await bell();
	await land('/sharing/groups/g1', { ...FRIENDS, name: 'Old friends' });
	expect(nameBox().value).toBe('Pal');
});

it('follows a name changed elsewhere while nothing is typed', async () => {
	await draw();
	await press('Show more: Friends');
	await land('/sharing/groups/g1', FRIENDS);
	await bell();
	await land('/sharing/groups/g1', { ...FRIENDS, name: 'Old friends' });
	expect(nameBox().value).toBe('Old friends');
});

it('follows a new name saved here, and keeps what is typed while it is being saved', async () => {
	await draw();
	await press('Show more: Friends');
	await land('/sharing/groups/g1', FRIENDS);
	await renameTo(' Pals ');
	await land('put /sharing/groups/g1', { ...FRIENDS, name: 'Pals' });
	expect(nameBox().value).toBe('Pals');

	await renameTo('Best pals');
	await type('Best pals ever');
	await land('put /sharing/groups/g1', { ...FRIENDS, name: 'Best pals' });
	expect(nameBox().value).toBe('Best pals ever');
});

it("does not draw the last group's guests under one just created", async () => {
	await draw();
	await press('Show more: Friends');
	await land('/sharing/groups/g1', FRIENDS);
	const [creating] = document.querySelectorAll<HTMLInputElement>('input[type="text"]');
	creating.value = 'Family';
	creating.dispatchEvent(new Event('input', { bubbles: true }));
	await press(GROUPS.create);
	await land('post /sharing/groups', row('g2', 'Family'));
	expect(inside()).toEqual([]);
	await land('/sharing/groups/g2', FAMILY);
	expect(inside()).toEqual(['Remove odo from Family']);
});
