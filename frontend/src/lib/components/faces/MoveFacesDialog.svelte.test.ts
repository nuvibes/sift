// SPDX-License-Identifier: AGPL-3.0-or-later
/* Where some faces should go: the other groups, one of their own, and nothing until one is picked. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import MoveFacesDialog from './MoveFacesDialog.svelte';

const face = (id: string) => ({ track_id: id, asset_id: `a-${id}`, started_ms: 0, ended_ms: 0 });
const GROUPS = [
	{ id: 'here', size: 9, status: 'unidentified', faces: [face('a')] },
	{ id: 'big', size: 1200, status: 'unidentified', faces: 'bcdef'.split('').map(face) },
	{ id: 'one', size: 1, status: 'unidentified', faces: [face('g')] }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onmove = vi.fn();

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function open(count = 2) {
	host = document.body.appendChild(document.createElement('div'));
	const props = reactiveProps({ open: true, count, fromPileId: 'here', onmove });
	drawn = mount(MoveFacesDialog, { target: host, props });
	await settle();
	return props;
}

const choices = () => [...document.querySelectorAll<HTMLButtonElement>('.choices button.choice')];
const move = () =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
		/^Move (this face|these \d+ faces|\d+ faces|1 face)$/.test(words(one))
	)!;

beforeEach(() => {
	onmove.mockReset();
	vi.spyOn(api, 'get').mockResolvedValue({ groups: GROUPS, total: 3, offset: 0 } as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

it('offers every group but the one they are in, by its faces and its size', async () => {
	await open();
	expect(words(document.body)).toContain('Where should 2 faces go?');
	expect(choices().slice(1).map(words)).toEqual(['1,200 faces', '1 face']);
	expect(choices()[1].querySelectorAll('img')).toHaveLength(4);
});

it('moves them into the group that was picked', async () => {
	await open();
	choices()[1].click();
	flushSync();
	move().click();
	expect(onmove).toHaveBeenCalledWith('big');
});

it('moves them into a group of their own', async () => {
	await open(1);
	expect(words(document.body)).toContain('Where should 1 face go?');
	choices()[0].click();
	flushSync();
	move().click();
	expect(onmove).toHaveBeenCalledWith(null);
});

it('moves nothing until something is picked', async () => {
	await open();
	move().click();
	expect(onmove).not.toHaveBeenCalled();
});

it('says a group of their own is the only choice where there is no other', async () => {
	vi.mocked(api.get).mockResolvedValue({ groups: [GROUPS[0]], total: 1, offset: 0 } as never);
	await open();
	expect(choices()).toHaveLength(1);
	expect(words(document.body)).toContain(
		"There aren't any other groups, so you can only move these faces to a new one."
	);
});

it('forgets what was picked once it is shut', async () => {
	const props = await open();
	choices()[1].click();
	await settle();
	props.open = false;
	await settle();
	props.open = true;
	await settle();
	move().click();
	expect(onmove).not.toHaveBeenCalled();
});
