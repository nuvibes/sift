// SPDX-License-Identifier: AGPL-3.0-or-later
/* The way back up from a folder several levels down. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import FolderPicker from './FolderPicker.svelte';
import { Picker } from './picker.svelte';

let drawn: Record<string, unknown> | undefined;
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

it('names every folder down to this one, and a press on one goes to it', () => {
	const picker = new Picker();
	picker.loading = false;
	picker.breadcrumb = [
		{ name: 'media', path: 'D:\\media' },
		{ name: 'beach', path: 'D:\\media\\beach' },
		{ name: 'june', path: 'D:\\media\\beach\\june' }
	];
	const open = vi.spyOn(picker, 'open').mockResolvedValue(undefined);
	drawn = mount(FolderPicker, { target: document.body, props: { picker, labelledBy: 'label' } });
	flushSync();
	const crumbs = [
		...document.querySelectorAll<HTMLButtonElement>('[aria-label="Folder location"] button')
	];
	expect(crumbs.map((one) => [words(one), one.getAttribute('aria-current')])).toEqual([
		['media', null],
		['beach', null],
		['june', 'true']
	]);
	crumbs[1].click();
	expect(open.mock.calls).toEqual([['D:\\media\\beach']]);
});
