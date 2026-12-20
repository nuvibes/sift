import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import FolderProperties from './FolderProperties.svelte';
import type { Folder } from './tree';
import type { components } from '$lib/api/schema';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
});

const FOLDER = { id: 'f1', name: 'Holidays', rel_path: 'Holidays' } as Folder;

describe("a folder's Properties", () => {
	it('says the size on disk as the app writes a size, with no byte count beside it', async () => {
		const answer = {
			location: 'D:/Pictures/Holidays',
			size_bytes: 1_572_864,
			file_count: 3,
			copies_on_disk: 3,
			folder_count: 1,
			created_at: null
		} as unknown as components['schemas']['FolderProperties'];
		const host = document.createElement('div');
		document.body.append(host);
		instance = mount(FolderProperties, {
			target: host,
			props: { propertiesOf: async () => answer }
		});
		await (
			instance as { askAboutProperties: (folder: Folder) => Promise<void> }
		).askAboutProperties(FOLDER);
		flushSync();
		const text = document.body.textContent ?? '';
		expect(text).toContain('Size on disk');
		expect(text).toContain('1.6 MB');
		expect(text).not.toContain('bytes');
	});
});
