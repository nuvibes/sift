// SPDX-License-Identifier: AGPL-3.0-or-later
/* A list that answers after another sheet was opened: each sheet lists its own kind, and a failure
 * is said only until a list loads. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import StartSwap from './StartSwap.svelte';

interface Out {
	land: (answer: unknown) => void;
	refuse: (why: Error) => void;
}

let drawn: Record<string, unknown> | undefined;
let out: Record<string, Out>;

beforeEach(async () => {
	out = {};
	vi.spyOn(savedSearches, 'ensure').mockResolvedValue(undefined as never);
	vi.spyOn(api, 'post').mockResolvedValue({} as never);
	vi.spyOn(api, 'get').mockImplementation(
		((path: string) =>
			new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
				out[path] = { land, refuse };
			})) as never
	);
	drawn = mount(StartSwap, {
		target: document.body,
		props: reactiveProps({ pickOnly: true, chosen: [] })
	});
	await settle();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function press(label: string): Promise<void> {
	[...document.querySelectorAll<HTMLElement>('button')]
		.find((one) => words(one) === label)!
		.click();
	await settle();
}

const page = (id: string, name: string) => ({
	items: [{ id, name, asset_count: 1, links: [], aliases: [] }],
	total: 1
});
const listed = () => [...document.querySelectorAll('.rows button')].map((one) => words(one)).join();
const FAILED = "That list couldn't be loaded. Try again.";

it('lists what the open sheet asks for, whichever answer comes last', async () => {
	await press('Choose people');
	await press('Cancel');
	await press('Choose tags');
	out['/tags'].land(page('t1', 'pier'));
	await settle();
	out['/people'].land(page('p1', 'Wren Hale'));
	await settle();
	expect(listed()).toContain('pier');
	expect(listed()).not.toContain('Wren Hale');
});

it('says nothing over the open sheet about a list no longer asked for', async () => {
	await press('Choose people');
	await press('Cancel');
	await press('Choose tags');
	out['/people'].refuse(new Error('no'));
	await settle();
	expect(words(document.body)).not.toContain(FAILED);
});

it('takes the failure away when a list is asked for again', async () => {
	await press('Choose people');
	out['/people'].refuse(new Error('no'));
	await settle();
	expect(words(document.body)).toContain(FAILED);
	await press('Cancel');
	await press('Choose tags');
	out['/tags'].land(page('t1', 'pier'));
	await settle();
	expect(words(document.body)).not.toContain(FAILED);
});
