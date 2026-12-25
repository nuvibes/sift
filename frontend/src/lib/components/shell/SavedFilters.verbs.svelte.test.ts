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

const nameBox = () =>
	host.querySelector<HTMLInputElement>('input[aria-label="Rename runway clips"]');

async function rename(to: string, key: string): Promise<void> {
	await pick('Rename');
	const box = nameBox()!;
	box.value = to;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	box.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
	await settle();
}

describe('Rename', () => {
	it('sends the new name on Enter, trimmed, and shuts the field', async () => {
		draw();
		await rename(' Harbor ', 'Enter');
		expect(savedSearches.rename).toHaveBeenCalledWith('one', 'Harbor');
		expect(nameBox()).toBeNull();
	});

	it('sends nothing for the same name, an empty one, or Escape', async () => {
		draw();
		await rename('runway clips ', 'Enter');
		await rename('  ', 'Enter');
		await rename('Harbor', 'Escape');
		expect(nameBox()).toBeNull();
		expect(savedSearches.rename).not.toHaveBeenCalled();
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
		["Sift couldn't rename the filter", { tone: 'error' }],
		["Sift couldn't save the filter", { tone: 'error' }],
		["Sift couldn't change what this page opens with", { tone: 'error' }],
		["Sift couldn't delete the filter", { tone: 'error' }]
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
	expect(show.mock.calls).toEqual(Array(4).fill([said, { tone: 'error' }]));
});
