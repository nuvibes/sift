import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import UserGrants from './UserGrants.svelte';

let shared: number;
let things: { id: string; name: string }[];
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	shared = 1;
	things = [{ id: 'p1', name: 'marram' }];
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/sharing/granted') {
			return {
				user_id: 'u2',
				username: 'wrenfield',
				role: 'guest',
				files: 5,
				hidden_files: 0,
				kinds: [{ kind: 'person', shared, restricted: 0 }]
			} as never;
		}
		if (path === '/sharing/granted/things') {
			return {
				items: things.map((one) => ({
					...one,
					within: null,
					place: null,
					created_at: 1_700_000_000,
					files: 5,
					hidden_files: 0,
					hidden: false,
					restricted: false
				}))
			} as never;
		}
		throw new Error(`unexpected read of ${path}`);
	});
	// The Share sheet's one read of who each thing is shared with.
	vi.spyOn(api, 'post').mockImplementation(async (path: string, sent?: unknown) => {
		if (path !== '/sharing/on') throw new Error(`unexpected write to ${path}`);
		const asked = (sent as { body: { things: unknown[] } }).body.things;
		return asked.map(() => ({ grants: [], groups: [] })) as never;
	});
	drawn = mount(UserGrants, { target: document.body, props: { user: 'u2' } }) as Record<
		string,
		unknown
	>;
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

const press = (label: string) =>
	until(() => document.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`));

it('opens the sharing of the one thing whose Edit sharing was pressed', async () => {
	(await press('Show more: People')).click();
	(await press('Edit sharing for marram')).click();

	const sheet = await until(() => document.querySelector('[role="dialog"]'));
	expect(sheet.textContent).toContain('marram');
	await vi.waitFor(() =>
		expect(
			vi.mocked(api.post).mock.calls.some((call) => JSON.stringify(call).includes('p1')),
			'the sharing read is about another thing'
		).toBe(true)
	);
});

it('reads the open list and its count again when a share changes anywhere', async () => {
	(await press('Show more: People')).click();
	await until(() => document.querySelector('a[href="/people/p1"]'));

	shared = 2;
	things = [...things, { id: 'p2', name: 'thrift' }];
	libraryChanges.changed();

	const added = await until(() => document.querySelector('a[href="/people/p2"]'));
	expect(added.textContent).toBe('thrift');
	expect(document.querySelector('.figure')?.textContent).toBe('2');
});
