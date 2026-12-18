// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A name on a file that a pass put there, not a face on the file, carries its origin's glyph in
 * the People chip and says the origin in the chip's name; a name a person or a face gave draws as
 * before.
 */
import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import FileBandRows from './FileBandRows.svelte';
import { FileBand } from './file-band.svelte';
import { nameOrigin } from '$lib/people/origin';
import { noServerAt } from '../../test-setup';

/* The settings the shell reads on its own: nothing here is about them. */
noServerAt('/api/settings/interface');

let shown: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (shown) unmount(shown);
	shown = null;
	document.body.innerHTML = '';
});

it('marks a name a folder gave and leaves a name a face gave plain', () => {
	const band = new FileBand(() => 'f1');
	band.people = [
		{ id: 'p1', name: 'Nadia Vance', source: 'folder', source_name: 'its folder' },
		{ id: 'p2', name: 'Priya Sandoval', source: null, source_name: null }
	];
	const host = document.createElement('div');
	document.body.append(host);
	shown = mount(FileBandRows, { target: host, props: { band, fileId: 'f1' } });
	flushSync();

	const marks = host.querySelectorAll('.origin');
	expect(marks).toHaveLength(1);
	const chips = [...host.querySelectorAll('a[href*="/people/"]')];
	const labels = chips.map((chip) => chip.getAttribute('aria-label'));
	expect(labels).toContain('Nadia Vance, Sift: from a folder name');
	expect(labels.some((one) => one?.startsWith('Priya Sandoval,'))).toBe(false);
});

it('says each origin in the words the Enriched by column uses', () => {
	expect(nameOrigin({ source: null })).toBeNull();
	expect(nameOrigin({ source: 'folder' })?.label).toBe('Sift: from a folder name');
	expect(nameOrigin({ source: 'filename' })?.label).toBe('Sift: from a file name');
	expect(nameOrigin({ source: 'stash_box', source_name: 'StashDB' })?.label).toBe(
		'Stash-box: StashDB'
	);
	expect(nameOrigin({ source: 'username', source_name: 'harlowquin' })?.label).toBe(
		'Sift: from the Username harlowquin'
	);
	expect(nameOrigin({ source: 'something_new' })?.label).toBe('Sift: from a task over the library');
});
