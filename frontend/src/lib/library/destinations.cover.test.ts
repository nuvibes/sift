// SPDX-License-Identifier: AGPL-3.0-or-later
/* The folders a chooser lists, read again when something rings while it is on screen. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get, put: vi.fn() }
}));

import { libraryChanges, settingChanges } from './changes.svelte';
import { Destinations } from './destinations.svelte';

let names: string[];
let screen: Record<string, unknown>;
let chooser: Destinations;

beforeEach(() => {
	names = ['beach'];
	get
		.mockReset()
		.mockImplementation(async (path: string) =>
			path === '/site-options'
				? { default: { dest_folder_id: null }, sites: [] }
				: { folders: names.map((name) => ({ id: name, name, rel_path: name })) }
		);
	chooser = new Destinations();
	screen = mount((() => chooser.follow()) as unknown as Component, { target: document.body });
	flushSync();
});
afterEach(() => void unmount(screen));

const listed = () => chooser.placed.map((one) => one.label);

it('lists a folder added since, and reads again when a setting moves', async () => {
	await chooser.load();
	expect(listed()).toEqual(['beach']);

	names = ['beach', 'dunes'];
	libraryChanges.changed();
	flushSync();
	await vi.waitFor(() => expect(listed()).toEqual(['beach', 'dunes']));

	names = ['dunes'];
	settingChanges.changed();
	flushSync();
	await vi.waitFor(() => expect(listed()).toEqual(['dunes']));
});

it('asks for nothing on a bell before the list was first opened', () => {
	libraryChanges.changed();
	flushSync();
	expect(get).not.toHaveBeenCalled();
});
