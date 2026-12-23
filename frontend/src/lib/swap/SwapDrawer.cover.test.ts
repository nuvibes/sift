// SPDX-License-Identifier: AGPL-3.0-or-later
/* A swap started or joined from the drawer: where it leads, and what becomes of the picks. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { guide } from '$lib/tips/guide.svelte';
import { pressWithMouse } from '../../test-setup';
import { takeExchangePicks } from './exchange';
import { swapMode, type SwapPick } from './mode.svelte';
import SwapDrawer from './SwapDrawer.svelte';

const PICKS: SwapPick[] = [
	{ kind: 'tag', id: 't1', name: 'beach' },
	{ kind: 'asset', id: 'a1', name: 'wrenfield_1.mp4' }
];

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');
let drawn: Record<string, unknown> | undefined;

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

async function press(label: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLElement>('button, [role="tab"]')].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`nothing to press says ${label}`);
	found.click();
	flushSync();
	await settle();
}

async function chooseFolder(): Promise<void> {
	const label = [...document.querySelectorAll('label')].find((one) =>
		/received files/.test(words(one))
	)!;
	pressWithMouse(document.getElementById(label.getAttribute('for')!));
	const option = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector('.ui-select-item');
		if (!found) throw new Error('no folder to choose');
		return found;
	});
	pressWithMouse(option);
	await settle();
}

async function join(label: string): Promise<void> {
	const box = document.querySelector<HTMLTextAreaElement>('textarea')!;
	box.value = 'example-token';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await chooseFolder();
	await press(label);
}

function swapPicks(): { kind: string; id: string }[] {
	return PICKS.map(({ kind, id }) => ({ kind, id }));
}

const sentTo = (path: string) => post.mock.calls.filter(([one]) => one === path);

beforeEach(async () => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { configurable: true, value: () => false });
		}
	}
	vi.spyOn(guide, 'offer').mockResolvedValue();
	vi.mocked(goto).mockClear();
	get.mockReset().mockImplementation(async (path: string) => {
		if (path === '/swap/tunnels')
			return [{ id: 'tun1', name: 'dunes', can_host: true, endpoint: null, rate_bps: null }];
		if (path === '/library/folders')
			return { folders: [{ id: 'f1', name: 'arrivals', rel_path: 'arrivals', writable: true }] };
		if (path === '/site-options') return { default: { dest_folder_id: null }, sites: [] };
		return [];
	});
	post
		.mockReset()
		.mockImplementation(async (path: string) =>
			path === '/swap/weigh'
				? { files: 1, bytes: 1, left_out: [], left_out_other: 0 }
				: { session_id: 's 1' }
		);
	swapMode.enter();
	swapMode.takeMany(PICKS);
	drawn = mount(SwapDrawer, { target: document.body }) as Record<string, unknown>;
	flushSync();
	await settle();
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	swapMode.leave();
	sessionStorage.clear();
	document.body.innerHTML = '';
});

it('takes a file out from its chip and leaves the rest picked', () => {
	document.querySelector<HTMLElement>('[aria-label="Remove wrenfield_1.mp4"]')!.click();
	flushSync();
	expect(swapMode.picks).toEqual([PICKS[0]]);
	expect(document.querySelector('a[href="/asset/a1"]')).toBeNull();
});

it('starts a swap of the picks, leaves the mode and goes to that swap', async () => {
	await press('Start');
	expect(sentTo('/swap/start')).toEqual([
		['/swap/start', { body: { chosen: swapPicks(), tunnel_id: 'tun1', share_boxes: true } }]
	]);
	expect(swapMode.on).toBe(false);
	expect(swapMode.picks).toEqual([]);
	expect(goto).toHaveBeenCalledExactlyOnceWith('/swap?session=s+1');
});

it('joins a swap under Receive, leaves the mode and goes to it, the picks kept for nobody', async () => {
	await press('Receive');
	await join('Join the swap');
	expect(sentTo('/swap/join')).toEqual([
		['/swap/join', { body: { token: 'example-token', dest_folder_id: 'f1', tunnel_id: 'tun1' } }]
	]);
	expect(swapMode.on).toBe(false);
	expect(goto).toHaveBeenCalledExactlyOnceWith('/swap?session=s+1');
	expect(takeExchangePicks('s 1')).toEqual([]);
});

describe('under Exchange', () => {
	beforeEach(() => press('Exchange'));

	it('is a token to give, or one to paste, and back', async () => {
		expect(words(document.body)).toContain('Start the exchange');
		expect(document.querySelector('textarea')).toBeNull();
		await press('Join an exchange instead');
		expect(document.querySelector('textarea')).not.toBeNull();
		expect(words(document.body)).toContain('Sift offers what you chose.');
		await press('Start the exchange instead');
		expect(document.querySelector('textarea')).toBeNull();
	});

	it('joins with the picks kept as what this side offers', async () => {
		await press('Join an exchange instead');
		await join('Join the exchange');
		expect(swapMode.on).toBe(false);
		expect(swapMode.picks).toEqual([]);
		expect(goto).toHaveBeenCalledExactlyOnceWith('/swap?session=s+1&exchange=1');
		expect(takeExchangePicks('s 1')).toEqual(PICKS);
	});
});
