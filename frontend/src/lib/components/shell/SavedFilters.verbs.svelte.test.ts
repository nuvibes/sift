// SPDX-License-Identifier: AGPL-3.0-or-later
/* A saved filter's own verbs: a new name, what filters the screen now, the page it opens, and
 * its deletion, with what is said when one is refused. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import SavedFilters from './SavedFilters.svelte';
import { stage } from './stage.svelte';

const KEPT = {
	id: 'one',
	name: 'runway clips',
	query: 'tags=runway',
	kind: 'asset',
	opens_wall: null
};

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	show.mockReset();
	savedSearches.items = [{ ...KEPT }] as never;
	savedSearches.loaded = true;
	savedSearches.editing = null;
	for (const verb of ['rename', 'update', 'openWith', 'remove'] as const) {
		vi.spyOn(savedSearches, verb).mockResolvedValue(undefined as never);
	}
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	savedSearches.items = [];
	savedSearches.loaded = false;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function draw(props: object = {}): void {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(SavedFilters, {
		target: host,
		props: { current: 'tags=beach', onapply: vi.fn(), wall: 'files', ...props }
	});
	flushSync();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function pick(label: string): Promise<void> {
	host
		.querySelector('.menu-dots')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const row = [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!row) throw new Error(`no row reading ${label}`);
	row.click();
	await settle();
}

const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');
const nameBox = () => dialog()?.querySelector<HTMLInputElement>('input') ?? null;
const save = () => dialog()!.querySelector<HTMLButtonElement>('.confirm')!;

async function typeName(to: string): Promise<void> {
	await pick('Rename');
	const box = nameBox();
	if (!box) throw new Error('no dialog to type the name in');
	box.value = to;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

/** Leaving by a key; the dialog is drawn a moment longer, so its going is waited for. */
async function rename(to: string, key: string): Promise<void> {
	await typeName(to);
	nameBox()!.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }));
	await settle();
	await vi.waitFor(() => {
		flushSync();
		expect(dialog()).toBeNull();
	});
}

describe('Rename', () => {
	it('opens a dialog on the name as it is, and draws no box in the list', async () => {
		draw();
		await pick('Rename');
		expect(words(dialog()!.querySelector('.title')!)).toBe('Rename "runway clips"?');
		expect(nameBox()?.value).toBe('runway clips');
		expect(nameBox()?.maxLength).toBe(120);
		expect(host.querySelector('input')).toBeNull();
		await vi.waitFor(() => expect(document.activeElement).toBe(nameBox()));
		expect(words(host.querySelector('.kept .name')!)).toContain('runway clips');
	});

	it('sends the new name on Enter, trimmed, and shuts', async () => {
		draw();
		await rename(' Harbor ', 'Enter');
		expect(savedSearches.rename).toHaveBeenCalledExactlyOnceWith('one', 'Harbor');
	});

	it('sends the new name from Save', async () => {
		draw();
		await typeName('Harbor');
		save().click();
		await settle();
		expect(savedSearches.rename).toHaveBeenCalledExactlyOnceWith('one', 'Harbor');
	});

	it('sends nothing for the same name, or Escape, which forgets what was typed', async () => {
		draw();
		await rename('runway clips ', 'Enter');
		await rename('Harbor', 'Escape');
		expect(savedSearches.rename).not.toHaveBeenCalled();
		await pick('Rename');
		expect(nameBox()?.value).toBe('runway clips');
	});

	it('stays up on an empty name, with Save greyed', async () => {
		draw();
		await typeName('  ');
		expect(save().disabled).toBe(true);
		nameBox()!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();
		expect(nameBox()).not.toBeNull();
		expect(savedSearches.rename).not.toHaveBeenCalled();
	});

	it("says a name is taken in the server's sentence, which names it", async () => {
		const taken = 'You already have a saved filter called "Harbor".';
		vi.mocked(savedSearches.rename).mockRejectedValue(
			new ApiError(409, taken, taken, undefined, false, true)
		);
		draw();
		await rename('Harbor', 'Enter');
		expect(show).toHaveBeenCalledExactlyOnceWith(taken, {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('keeps its own sentence for a refusal the server did not word for a person', async () => {
		vi.mocked(savedSearches.rename).mockRejectedValue(
			new ApiError(409, "That's already done.", 'row is held')
		);
		draw();
		await rename('Harbor', 'Enter');
		expect(show).toHaveBeenCalledExactlyOnceWith("Sift couldn't rename the filter", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('is drawn in the screen that fills the window, where one does', async () => {
		const filled = document.body.appendChild(document.createElement('div'));
		stage.register(filled);
		stage.filling = true;
		try {
			draw();
			await pick('Rename');
			expect(filled.contains(dialog())).toBe(true);
		} finally {
			stage.filling = false;
			stage.register(null);
		}
	});
});

describe('the page it opens', () => {
	it('is this one, and then everything again', async () => {
		draw();
		await pick('Open this page with this filter');
		expect(savedSearches.openWith).toHaveBeenLastCalledWith('one', 'files');
		expect(show).toHaveBeenLastCalledWith('This page now opens with "runway clips"', {
			tone: 'success'
		});
		savedSearches.items = [{ ...KEPT, opens_wall: 'files' }] as never;
		flushSync();
		await pick("Don't open this page with this filter");
		expect(savedSearches.openWith).toHaveBeenLastCalledWith('one', null);
		expect(show).toHaveBeenLastCalledWith('This page now opens without a filter', {
			tone: 'success'
		});
	});
});

describe('Update from current filters', () => {
	it("keeps what filters the screen, under the filter's own name and wall", async () => {
		draw();
		await pick('Update from current filters');
		expect(savedSearches.update).toHaveBeenCalledWith('runway clips', 'tags=beach', 'asset');
		expect(show).toHaveBeenCalledWith('Updated the saved filter "runway clips"', {
			tone: 'success'
		});
	});
});

it('says which verb was refused', async () => {
	for (const verb of ['rename', 'update', 'openWith', 'remove'] as const) {
		vi.mocked(savedSearches[verb]).mockRejectedValue(new Error('no'));
	}
	draw();
	await rename('Harbor', 'Enter');
	await pick('Update from current filters');
	await pick('Open this page with this filter');
	await pick('Delete');
	expect(savedSearches.remove).toHaveBeenCalledWith('one');
	expect(show.mock.calls).toEqual([
		["Sift couldn't rename the filter", { tone: 'error', failure: expect.anything() }],
		["Sift couldn't save the filter", { tone: 'error', failure: expect.anything() }],
		[
			"Sift couldn't change what this page opens with",
			{ tone: 'error', failure: expect.anything() }
		],
		["Sift couldn't delete the filter", { tone: 'error', failure: expect.anything() }]
	]);
});

it("says the server's own sentence where a refusal has one", async () => {
	const said = 'Too many requests. Try again in a moment.';
	for (const verb of ['rename', 'update', 'openWith', 'remove'] as const) {
		vi.mocked(savedSearches[verb]).mockRejectedValue(
			new ApiError(429, said, said, undefined, false, true)
		);
	}
	draw();
	await rename('Harbor', 'Enter');
	await pick('Update from current filters');
	await pick('Open this page with this filter');
	await pick('Delete');
	expect(show.mock.calls).toEqual(
		Array(4).fill([said, { tone: 'error', failure: expect.anything() }])
	);
});
