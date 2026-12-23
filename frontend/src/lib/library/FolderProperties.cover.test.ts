// SPDX-License-Identifier: AGPL-3.0-or-later
/* A folder's Properties: when it was made, what is left where the disk cannot be read, and the
 * panel closed or moved to another folder while an answer is on its way. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import type { components } from '$lib/api/schema';
import { words } from '$lib/design/testing.svelte';
import FolderProperties from './FolderProperties.svelte';
import type { Folder } from './tree';

type Facts = components['schemas']['FolderProperties'];

const BEACH = { id: 'f1', name: 'beach', rel_path: 'media/beach', hidden: true } as Folder;
const DUNES = { id: 'f2', name: 'dunes', rel_path: 'media/dunes', shared: true } as Folder;
const FACTS: Facts = {
	location: 'D:/media/beach',
	size_bytes: 0,
	file_count: 1,
	copies_on_disk: 1,
	folder_count: 2,
	created_at: new Date(2019, 5, 4, 12).getTime() / 1000
};

const propertiesOf = vi.fn<(folder: Folder) => Promise<Facts>>();
let panel: { askAboutProperties: (folder: Folder) => Promise<void> };

beforeEach(() => {
	propertiesOf.mockReset();
	panel = mount(FolderProperties, {
		target: document.body,
		props: { propertiesOf }
	}) as typeof panel;
});

afterEach(() => {
	void unmount(panel);
	document.body.innerHTML = '';
});

const sheet = () => document.querySelector<HTMLElement>('.folder-facts');
const text = () => words(sheet());

it('says when the folder was made, and how much is in it', async () => {
	propertiesOf.mockResolvedValue(FACTS);
	await panel.askAboutProperties(BEACH);
	flushSync();
	expect(text()).toMatch(/Created .*2019/);
	expect(text()).toContain('1 File, 2 Folders');
});

it('keeps what is still true of a folder whose disk cannot be read', async () => {
	propertiesOf.mockRejectedValue(new Error('no'));
	await panel.askAboutProperties(BEACH);
	flushSync();
	expect(text()).toContain('Location media/beach');
	expect(text()).toMatch(/Hidden\s+Yes/);
	expect(text()).not.toContain('Size on disk');
	expect(text()).not.toContain('Reading');
});

it('draws nothing of a folder it was moved on from', async () => {
	let late = (_why: Error) => {};
	propertiesOf.mockReturnValueOnce(new Promise((_done, refuse) => (late = refuse)));
	propertiesOf.mockResolvedValueOnce({ ...FACTS, location: 'D:/media/dunes' });
	const first = panel.askAboutProperties(BEACH);
	await panel.askAboutProperties(DUNES);
	late(new Error('no'));
	await first;
	flushSync();
	expect(text()).toContain('D:/media/dunes');
	expect(text()).toContain('Size on disk');
});

it('closes on Escape, and opens again on the next folder asked about', async () => {
	propertiesOf.mockResolvedValue(FACTS);
	await panel.askAboutProperties(BEACH);
	flushSync();
	sheet()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(sheet()).toBeNull();
	});
	await panel.askAboutProperties(BEACH);
	flushSync();
	expect(text()).toContain('D:/media/beach');
});
