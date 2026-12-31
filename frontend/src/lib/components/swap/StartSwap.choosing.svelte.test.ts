// SPDX-License-Identifier: AGPL-3.0-or-later
/* Choosing what to offer: each sheet's own list, what is picked and taken back, what is bound out
 * for a guest's offer, and the way a swap goes. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import StartSwap from './StartSwap.svelte';
import type { Chosen } from './swap';

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let refuse: string | null;

const row = (id: string, name: string) => ({ id, name, asset_count: 3, links: [], aliases: [] });
const LISTS: Record<string, object[]> = {
	'/people': [row('p1', 'Wren Hale')],
	'/sites': [row('s1', 'lantern')],
	'/tags': [row('t1', 'pier')],
	'/collections': [row('c1', 'Summer')],
	'/photo-sets': [row('x1', 'Dusk')],
	'/faces/known': [{ ...row('p2', 'Odo Venne'), faces: 30, starters: 0 }]
};

beforeEach(() => {
	refuse = null;
	vi.spyOn(api, 'get').mockImplementation((async (path: string) => {
		if (path === refuse) throw new Error('no');
		if (path === '/swap/tunnels') return [];
		const items = LISTS[path] ?? [];
		return { items, total: items.length, shareable: 0 };
	}) as never);
	vi.spyOn(api, 'post').mockResolvedValue({} as never);
	vi.spyOn(savedSearches, 'ensure').mockResolvedValue(undefined as never);
	vi.spyOn(savedSearches, 'on').mockReturnValue([{ id: 'q1', name: 'Favorites' }] as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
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

async function draw(props: Record<string, unknown> = {}) {
	const bound = reactiveProps({ chosen: [] as Chosen[], shareBoxes: true, ...props });
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(StartSwap, { target: host, props: bound });
	await settle();
	return bound;
}

const button = (label: string, within: ParentNode = document) =>
	[...within.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);

async function press(label: string, within: ParentNode = document): Promise<void> {
	const found = button(label, within);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

async function choose(sheet: string, name: string): Promise<void> {
	await press(sheet, host);
	const found = [...document.querySelectorAll<HTMLButtonElement>('.rows button')].find((one) =>
		words(one).includes(name)
	);
	if (!found) throw new Error(`${name} is not in the sheet`);
	found.click();
	await settle();
	await press('Add');
}

const chips = () =>
	[...host.querySelectorAll('button[aria-label^="Remove "]')].map((one) =>
		one.getAttribute('aria-label')
	);

describe("a guest's own offer", () => {
	it('is picked from each kind of list, and bound out as it changes', async () => {
		const bound = await draw({ pickOnly: true });
		await choose('Choose people', 'Wren Hale');
		await choose('Choose Sites', 'lantern');
		await choose('Choose Tags', 'pier');
		await choose('Choose Collections', 'Summer');
		await choose('Choose Photo Sets', 'Dusk');
		await choose('Choose facial fingerprints', 'Odo Venne');
		expect(bound.chosen).toEqual([
			{ kind: 'person', id: 'p1' },
			{ kind: 'site', id: 's1' },
			{ kind: 'tag', id: 't1' },
			{ kind: 'collection', id: 'c1' },
			{ kind: 'photo_set', id: 'x1' },
			{ kind: 'facial_fingerprints', id: 'p2' }
		]);

		await press('Remove lantern');
		expect(bound.chosen).toHaveLength(5);
		expect(chips()).not.toContain('Remove lantern');
	});

	it('holds one of a thing however often it is picked, and keeps a person apart from their fingerprints', async () => {
		LISTS['/faces/known'] = [{ ...row('p1', 'Wren Hale'), faces: 30, starters: 0 }];
		const bound = await draw({
			pickOnly: true,
			initial: [{ kind: 'person', id: 'p1', name: 'Wren Hale' }]
		});
		await choose('Choose people', 'Wren Hale');
		expect(bound.chosen).toEqual([{ kind: 'person', id: 'p1' }]);
		await choose('Choose facial fingerprints', 'Wren Hale');
		expect(bound.chosen).toHaveLength(2);
	});

	it('says whether they only receive, and carries the stash-box ids only while ticked', async () => {
		const bound = await draw({ pickOnly: true, sendsOnly: true });
		expect(words(host)).toContain('The other person only receives');
		host.querySelector<HTMLElement>('.ticked button, .ticked input')!.click();
		await settle();
		expect(bound.shareBoxes).toBe(false);
	});
});

describe('on a phone', () => {
	const rows = () => [...host.querySelectorAll<HTMLElement>('.pick-row')].map(words);
	const row = (kind: string) =>
		[...host.querySelectorAll<HTMLElement>('.pick-row')].find((one) =>
			words(one).startsWith(kind)
		)!;

	it('is a row for each kind, with what is chosen at its end', async () => {
		phoneWidth.yes = true;
		const bound = await draw({ pickOnly: true });
		expect(rows()).toEqual([
			'People None',
			'Sites None',
			'Tags None',
			'Collections None',
			'Photo Sets None',
			'Facial fingerprints None'
		]);

		row('People').click();
		await settle();
		const sheet = document.querySelector('.pick-sheet')!;
		expect(sheet.classList.contains('from-foot'), 'not a sheet').toBe(true);
		expect(document.activeElement?.getAttribute('type'), 'the keyboard would rise').not.toBe(
			'search'
		);

		[...sheet.querySelectorAll<HTMLButtonElement>('.rows button')][0].click();
		await settle();
		await press('Add');
		expect(words(row('People'))).toBe('People Wren Hale');
		expect(bound.chosen).toEqual([{ kind: 'person', id: 'p1' }]);
	});

	it('takes a press anywhere on the line of a tick', async () => {
		phoneWidth.yes = true;
		const bound = await draw({ pickOnly: true });
		const line = host.querySelector<HTMLElement>('label.ticked')!;
		expect(words(line)).toBe('Include stash-box IDs');
		line.click();
		await settle();
		expect(bound.shareBoxes).toBe(false);
	});
});

describe('a list that cannot be read', () => {
	it('is said on the page', async () => {
		refuse = '/tags';
		await draw({ pickOnly: true });
		await press('Choose Tags', host);
		expect(words(host)).toContain("Sift couldn't load the list. Try again.");
	});
});

describe('the way a swap goes', () => {
	const way = async (name: string) => {
		const card = [...host.querySelectorAll<HTMLElement>('[role="radio"]')].find((one) =>
			words(one.closest('label') ?? one).includes(name)
		);
		if (!card) throw new Error(`no way called ${name}`);
		card.click();
		await settle();
	};

	it('offers nothing to choose when only they send', async () => {
		await draw();
		expect(words(host)).toContain('What to offer');
		await way('Receive');
		expect(button('Choose people', host)).toBeUndefined();
		await way('Exchange');
		expect(words(host)).toContain('What to send');
		expect(words(host)).toContain('Start the exchange');
	});

	it('is the last one with the device it is swapped again with', async () => {
		await draw({
			again: {
				device: 'abcd1234',
				name: 'Hollis',
				way: 'receive',
				chosen: [],
				tunnel_id: null,
				dest_folder_id: null
			}
		});
		expect(words(host)).toContain('Hollis');
		expect(button('Choose people', host)).toBeUndefined();
	});
});
