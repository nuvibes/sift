import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Component } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { vault } from '$lib/shell/vault.svelte';
import DeviceId from './DeviceId.svelte';
import Faces from './Faces.svelte';
import NamingTemplate from './NamingTemplate.svelte';
import Profile from './Profile.svelte';
import Users from './Users.svelte';
import Watermarks from './Watermarks.svelte';
import { COPY as BACKUP } from './Backup.search';
import { COPY as SWAPS } from './Swaps.search';

const mocks = vi.hoisted(() => ({
	never: () => new Promise<never>(() => {}),
	session: { viewer: { id: 'u1', username: 'kate', role: 'admin' }, isAdmin: true }
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.never, post: mocks.never, put: mocks.never, del: mocks.never }
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

async function unanswered(screen: Component): Promise<string> {
	drawn = mount(screen, { target: document.body });
	flushSync();
	await tick();
	flushSync();
	return words(document.body);
}

describe('a screen whose answer has not come', () => {
	it.each([
		['User Management', Users, 'No guests yet'],
		['Profile', Profile, 'No PIN yet'],
		['Profile', Profile, 'Create PIN'],
		['Swaps', DeviceId, SWAPS.deviceId.notYet],
		['Downloads', NamingTemplate, '0 words'],
		['Faces', Faces, 'faces.enabled'],
		['Faces', Faces, 'Export works while'],
		['Watermarks', Watermarks, 'Turned off']
	] as [string, Component, string][])('%s does not say it: %#', async (_name, screen, claim) => {
		vault.loaded = vault.pinSet = false;
		const said = await unanswered(screen);
		expect(said.length, 'nothing was drawn, so this proves nothing').toBeGreaterThan(20);
		expect(said).not.toContain(claim);
	});
});

it('names the database and nothing else until the contents of a backup are known', () => {
	expect(BACKUP.fileHolds('')).toBe('Save your whole library as one file, including the database.');
	expect(BACKUP.fileHolds('thumbnails')).toContain('the database, plus thumbnails.');
});
