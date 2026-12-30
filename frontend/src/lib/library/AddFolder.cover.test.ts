// SPDX-License-Identifier: AGPL-3.0-or-later
/* Adding a folder that is refused, and one Sift can read but not write. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { GREYED } from '$lib/tips/greyed';
import AddFolder from './AddFolder.svelte';
import type { Grants } from './grants-state.svelte';
import type { Library } from './library.svelte';
import type { Picker } from './picker.svelte';

let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
});

const BEACH = { name: 'beach', path: 'D:\\media\\beach' };

/** The dialog open, with the picker standing in one folder. */
async function openIn(
	folder: { writable: boolean; readOnlyMount: boolean; selected?: null },
	refusal?: string
) {
	const library = { busy: false, roots: [], addRoot: vi.fn(async () => refusal ?? null) };
	const picker = {
		open: vi.fn(async () => {}),
		openForSheet: vi.fn(async () => {}),
		scope: 'granted',
		selected: BEACH,
		atTopLevel: false,
		entries: [],
		trail: [],
		loading: false,
		failed: null,
		canGoUp: false,
		names: [],
		files: [],
		file: null,
		...folder
	};
	mounted = mount(AddFolder, {
		target: document.body,
		props: {
			library: library as unknown as Library,
			grants: { canAdd: false, ensure: vi.fn() } as unknown as Grants,
			picker: picker as unknown as Picker
		}
	});
	flushSync();
	[...document.querySelectorAll('button')].find((one) => words(one) === 'Add a folder')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('form.add')).not.toBeNull();
	});
	return { library, picker };
}

it('keeps the dialog open on a refusal, with the reason under the picker', async () => {
	const said = 'That folder is already in your library.';
	const { library, picker } = await openIn({ writable: true, readOnlyMount: false }, said);
	document
		.querySelector('form.add')!
		.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('#picker-error')).not.toBeNull();
	});
	expect(library.addRoot).toHaveBeenCalledWith(BEACH.path);
	expect(words(document.querySelector('#picker-error'))).toContain(said);
	expect(document.querySelector('[aria-describedby="picker-help picker-error"]')).not.toBeNull();
	expect(picker.open, 'the picker stays where it was').not.toHaveBeenCalled();
});

const note = () => words(document.querySelector('.add-body > .quiet'));

it('says a folder on a read-only mount can be shown and not changed', async () => {
	await openIn({ writable: false, readOnlyMount: true });
	expect(note()).toBe(
		"This folder is read-only for Sift. Sift can show everything in the folder, but can't delete, rename or move anything there."
	);
});

it('says when Sift is not allowed to write in the folder, and nothing where it is', async () => {
	await openIn({ writable: false, readOnlyMount: false });
	expect(note()).toBe(
		"Sift isn't allowed to write in this folder, so Sift can show everything in the folder but can't delete, rename or move anything there."
	);
	void unmount(mounted!);
	document.body.innerHTML = '';
	await openIn({ writable: true, readOnlyMount: false });
	expect(note()).toBe('');
});

it('says under the name of the press that no folder is picked yet', async () => {
	await openIn({ writable: true, readOnlyMount: false, selected: null });
	const add = document.querySelector<HTMLButtonElement>('form.add button[type="submit"]')!;
	expect(add.disabled).toBe(true);
	add.parentElement!.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	await vi.waitFor(() => {
		flushSync();
		const bubble = document.querySelector('[role="tooltip"]');
		expect(words(bubble?.querySelector('.heading'))).toBe(words(add));
		expect(words(bubble)).toContain(GREYED.noFolder);
	});
});
