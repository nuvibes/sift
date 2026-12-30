// SPDX-License-Identifier: AGPL-3.0-or-later
/* The last step of Add a folder: the folder's Move finished files rule, set before its first scan
   starts, or passed with one press. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import AddFolder from './AddFolder.svelte';
import type { Grants } from './grants-state.svelte';
import type { Library } from './library.svelte';
import { MOVE_COPY } from './move-rules.svelte';
import type { Picker } from './picker.svelte';

const NEW = { name: 'Incoming', path: 'C:\\Fast\\Incoming' };
const SHELF = { name: 'Shelf', path: 'D:\\Shelf' };

let mounted: Record<string, unknown> | null = null;
/** Every write, in the order it was asked for. */
let wrote: string[];
let put: ReturnType<typeof vi.spyOn>;

function listing(path = '') {
	return {
		entries: path ? [] : [SHELF],
		breadcrumb: path ? [SHELF] : [],
		path,
		file_count: 0,
		nothing_granted: false,
		writable: true,
		read_only_mount: false,
		files: []
	};
}

beforeEach(() => {
	wrote = [];
	vi.spyOn(api, 'get').mockImplementation(async (path: string, init?: unknown) =>
		path === '/library/browse'
			? listing((init as { query?: { path?: string } }).query?.path)
			: { rules: [] }
	);
	vi.spyOn(api, 'post').mockImplementation(async (path: string) => void wrote.push(path));
	put = vi.spyOn(api, 'put').mockImplementation(async (path: string, init?: unknown) => {
		wrote.push(`${path} ${JSON.stringify((init as { body: unknown }).body)}`);
	});
});

afterEach(async () => {
	if (mounted) await unmount(mounted, { outro: false });
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);
const step = () => document.querySelector<HTMLElement>('.rule-step');

async function until(check: () => void): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

async function press(label: string): Promise<void> {
	await until(() => expect(button(label)?.disabled, `${label} can't be pressed`).toBe(false));
	button(label)!.click();
	flushSync();
}

/** The sheet open with the new folder chosen, in a library of so many folders. */
async function choosing(roots: number) {
	const library = {
		busy: false,
		roots: Array.from({ length: roots }, (_, n) => ({ id: `r${n}` })),
		addRoot: vi.fn(async () => (wrote.push('add and read'), null as string | null)),
		addRootUnread: vi.fn(async () => {
			wrote.push('add');
			return { id: 'new' } as { id: string } | { refusal: string };
		}),
		readRoot: vi.fn(async () => void wrote.push('read'))
	};
	const picker = {
		open: vi.fn(async () => {}),
		openForSheet: vi.fn(async () => {}),
		scope: 'granted',
		selected: NEW,
		atTopLevel: false,
		writable: true,
		readOnlyMount: false,
		entries: [],
		breadcrumb: [NEW],
		loading: false,
		failed: null,
		canGoUp: false,
		names: [],
		files: [],
		file: null
	};
	mounted = mount(AddFolder, {
		target: document.body,
		props: {
			library: library as unknown as Library,
			grants: { ensure: vi.fn(async () => {}) } as unknown as Grants,
			picker: picker as unknown as Picker
		}
	});
	await press('Add a folder');
	await until(() => expect(document.querySelector('form.add')).not.toBeNull());
	return library;
}

async function toTheRule(): Promise<void> {
	await press(MOVE_COPY.next);
	await until(() => expect(step()).not.toBeNull());
}

async function pickTheShelf(): Promise<void> {
	await until(() => {
		const row = step()!.querySelector<HTMLElement>('.entry');
		expect(words(row)).toContain(SHELF.name);
		row!.click();
	});
	await until(() => expect(button(MOVE_COPY.addWith)?.disabled).toBe(false));
}

it('offers the rule in the same sheet, about the folder just chosen, and adds nothing yet', async () => {
	await choosing(1);
	await toTheRule();

	expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1);
	expect(document.querySelector('form.add')).toBeNull();
	expect(words(step())).toContain(`${MOVE_COPY.from} ${NEW.path}`);
	expect(words(step())).toContain(MOVE_COPY.help);
	expect(button(MOVE_COPY.addWith)!.disabled, 'no folder to move to yet').toBe(true);
	expect(wrote).toEqual([]);
});

it('adds the folder as ever when the step is passed', async () => {
	await choosing(1);
	await toTheRule();
	await press(MOVE_COPY.addWithout);

	await until(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	expect(wrote).toEqual(['add and read']);
	expect(put).not.toHaveBeenCalled();
});

it('saves the rule after the folder is added and before it is read', async () => {
	await choosing(1);
	await toTheRule();
	await pickTheShelf();
	await press(MOVE_COPY.addWith);

	await until(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	expect(wrote).toHaveLength(3);
	expect([wrote[0], wrote[2]]).toEqual(['add', 'read']);
	expect(JSON.parse(wrote[1].replace('/organize/rules ', ''))).toEqual({
		folder_path: NEW.path,
		target_path: SHELF.path,
		timing: 'finished',
		checked: true
	});
});

it('says a refused rule in the step, and still reads the folder without one', async () => {
	put.mockRejectedValue(new ApiError(409, 'refused', 'Those files would move twice.'));
	const library = await choosing(1);
	await toTheRule();
	await pickTheShelf();
	await press(MOVE_COPY.addWith);

	await until(() => expect(words(step())).toContain('Those files would move twice.'));
	expect(wrote, 'not read while its rule is still being set').toEqual(['add']);
	expect(button(MOVE_COPY.back), 'the folder is added, so there is no way back').toBeUndefined();

	await press(MOVE_COPY.addWithout);
	await until(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	expect(wrote).toEqual(['add', 'read']);
	expect(library.addRoot).not.toHaveBeenCalled();
});

it('adds the folder once however often its rule is tried', async () => {
	put.mockRejectedValueOnce(new ApiError(409, 'refused', 'Those files would move twice.'));
	await choosing(1);
	await toTheRule();
	await pickTheShelf();
	await press(MOVE_COPY.addWith);
	await until(() => expect(words(step())).toContain('Those files would move twice.'));
	await press(MOVE_COPY.addWith);

	await until(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	expect(wrote.filter((one) => one === 'add')).toHaveLength(1);
	expect(wrote.at(-1)).toBe('read');
});

it('steps back to the folder on Escape', async () => {
	await choosing(1);
	await toTheRule();
	document.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
	);

	await until(() => expect(document.querySelector('form.add')).not.toBeNull());
	expect(wrote).toEqual([]);
});

it('reads an added folder when the sheet is closed on a refused rule', async () => {
	put.mockRejectedValue(new ApiError(409, 'refused', 'Those files would move twice.'));
	await choosing(1);
	await toTheRule();
	await pickTheShelf();
	await press(MOVE_COPY.addWith);
	await until(() => expect(words(step())).toContain('Those files would move twice.'));

	document.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
	);

	await until(() => expect(wrote).toEqual(['add', 'read']));
});

it('goes back to the folder with nothing added', async () => {
	await choosing(1);
	await toTheRule();
	await press(MOVE_COPY.back);

	await until(() => expect(document.querySelector('form.add')).not.toBeNull());
	expect(wrote).toEqual([]);
});

it('says a folder that is refused under the picker it was chosen in', async () => {
	const library = await choosing(1);
	library.addRootUnread.mockResolvedValue({ refusal: 'That folder is already in your library.' });
	await toTheRule();
	await pickTheShelf();
	await press(MOVE_COPY.addWith);

	await until(() =>
		expect(words(document.querySelector('#picker-error'))).toContain('already in your library')
	);
	expect(put).not.toHaveBeenCalled();
	expect(library.readRoot).not.toHaveBeenCalled();
});

it('has no step for the first folder, with no other to move files to', async () => {
	await choosing(0);
	document
		.querySelector('form.add')!
		.dispatchEvent(new SubmitEvent('submit', { cancelable: true, bubbles: true }));

	await until(() => expect(wrote).toEqual(['add and read']));
	expect(step()).toBeNull();
});
