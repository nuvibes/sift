// SPDX-License-Identifier: AGPL-3.0-or-later
/* The press that starts a swap: what it says is missing, what it sends each way, and where a
   refusal is said. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

const held = vi.hoisted(() => ({ settings: vi.fn() }));
vi.mock('$lib/settings-ui/settings-view', async (real) => ({
	...(await real<typeof import('$lib/settings-ui/settings-view')>()),
	openSettings: held.settings
}));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import type { SwapStarted } from './swap';
import SwapLaunch from './SwapLaunch.svelte';

const STARTED: SwapStarted = {
	expires: 1,
	for_device: null,
	for_name: null,
	sentence: 'marsh reed dune',
	session_id: 's1',
	token: 'example-token'
};
const PICKS: ComponentProps<typeof SwapLaunch>['chosen'] = [{ kind: 'person', id: 'p1' }];
const TUNNEL = { id: 'tun1', name: 'dunes', can_host: true, endpoint: null, rate_bps: null };

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');
const onstarted = vi.fn();
let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let tunnels: (typeof TUNNEL)[];
let start: () => Promise<SwapStarted>;

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(props: Partial<ComponentProps<typeof SwapLaunch>> = {}): Promise<void> {
	drawn = mount(SwapLaunch, {
		target: host,
		props: { chosen: PICKS, onstarted, ...props }
	}) as Record<string, unknown>;
	flushSync();
	await settle();
}

const button = (label: string) =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);
const alerts = () => [...host.querySelectorAll('[role="alert"]')].map(words);
const sent = () => post.mock.calls.filter(([path]) => path === '/swap/start').map(([, one]) => one);

async function pressStart(): Promise<void> {
	button('Start')!.click();
	await settle();
}

async function chooseFolder(): Promise<void> {
	pressWithMouse(host.querySelector('#swap-receive-folder'));
	const option = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector('.ui-select-item');
		if (!found) throw new Error('no folder to choose');
		return found;
	});
	pressWithMouse(option);
	await settle();
}

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture']) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { configurable: true, value: () => false });
		}
	}
	tunnels = [TUNNEL];
	start = async () => STARTED;
	get.mockReset().mockImplementation(async (path: string) => {
		if (path === '/swap/tunnels') return tunnels;
		if (path === '/library/folders')
			return { folders: [{ id: 'f1', name: 'arrivals', rel_path: 'arrivals', writable: true }] };
		return { default: { dest_folder_id: null }, sites: [] };
	});
	post
		.mockReset()
		.mockImplementation(async (path: string) =>
			path === '/swap/start' ? start() : { files: 1, bytes: 10, left_out: [], left_out_other: 0 }
		);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	onstarted.mockReset();
	held.settings.mockReset();
});

describe('Start with something missing', () => {
	it('says to choose something to offer', async () => {
		await draw({ chosen: [] });
		await pressStart();
		expect(alerts()).toEqual(['Choose something to offer, then start.']);
		expect(sent()).toEqual([]);
	});

	it('says to choose a folder, under the folder, where files come back', async () => {
		await draw({ way: 'exchange' });
		await pressStart();
		expect(alerts()).toEqual(['Choose a folder to put received files in.']);
		expect(host.querySelector('#swap-receive-folder-error')).not.toBeNull();
		expect(sent()).toEqual([]);
	});

	it('says to choose a tunnel, and with none at all leads to where one is added', async () => {
		tunnels = [];
		await draw();
		expect(words(host)).toContain("You don't have a tunnel yet");
		button('Open Sites and Tunnels settings')!.click();
		expect(held.settings).toHaveBeenCalledExactlyOnceWith('sites', 'sites.tunnels');
		await pressStart();
		expect(alerts()).toEqual(['Choose a tunnel for the swap to go through.']);
		expect(sent()).toEqual([]);
	});

	it('offers the tunnel there is, and never says that none is there', async () => {
		await draw();
		expect(words(host)).not.toContain("You don't have a tunnel yet");
		expect(button('Open Sites and Tunnels settings')).toBeUndefined();
		const chooser = host.querySelector('#swap-tunnel-host')!;
		expect(words(chooser)).toContain('dunes');
		expect(chooser.closest('.gone')).toBeNull();
	});
});

describe('Start', () => {
	it('sends the picks through the tunnel, for one device where it is for one', async () => {
		await draw({ forDevice: 'device-9' });
		host.querySelector<HTMLElement>('[aria-label="Share stash-box ids"]')!.click();
		flushSync();
		await pressStart();
		expect(sent()).toEqual([
			{
				body: {
					chosen: PICKS,
					tunnel_id: 'tun1',
					share_boxes: false,
					for_device: 'device-9'
				}
			}
		]);
		expect(onstarted).toHaveBeenCalledExactlyOnceWith(STARTED);
	});

	it('sends the folder too under Exchange, once it says where files land', async () => {
		await draw({ way: 'exchange' });
		await pressStart();
		await chooseFolder();
		expect(words(host.querySelector('.note'))).toContain(
			'a new folder for this exchange inside arrivals'
		);
		await pressStart();
		expect(sent()).toEqual([
			{
				body: {
					chosen: PICKS,
					tunnel_id: 'tun1',
					share_boxes: true,
					dest_folder_id: 'f1',
					two_way: true
				}
			}
		]);
		expect(alerts(), 'what was missing is still said').toEqual([]);
	});

	it('offers nothing where it only receives', async () => {
		await draw({ chosen: [], way: 'receive' });
		await chooseFolder();
		await pressStart();
		expect(sent()).toMatchObject([
			{ body: { chosen: [], receive: true, dest_folder_id: 'f1', tunnel_id: 'tun1' } }
		]);
	});

	it('cannot be pressed twice while it is on its way', async () => {
		let answer = (_: SwapStarted): void => undefined;
		start = () => new Promise((done) => (answer = done));
		await draw();
		await pressStart();
		const pressed = host.querySelector<HTMLButtonElement>('[data-tip="swap-start"]')!;
		expect(pressed.disabled).toBe(true);
		answer(STARTED);
		await settle();
		expect(pressed.disabled).toBe(false);
		expect(onstarted).toHaveBeenCalledTimes(1);
	});
});

describe('a refused Start', () => {
	const refuse = (failure: Error) => (start = () => Promise.reject(failure));

	it("is said in the server's words over Start, and can be pressed again", async () => {
		refuse(new ApiError(409, 'refused', 'Another swap is running.'));
		await draw();
		await pressStart();
		expect(alerts()).toEqual(['Another swap is running.']);
		expect(onstarted).not.toHaveBeenCalled();
		start = async () => STARTED;
		await pressStart();
		expect(alerts()).toEqual([]);
		expect(onstarted).toHaveBeenCalledTimes(1);
	});

	it('is said under the folder where it is about the folder', async () => {
		refuse(new ApiError(409, 'refused', "Sift can't write there.", 'dest_folder_id'));
		await draw({ way: 'exchange' });
		await chooseFolder();
		await pressStart();
		expect(alerts()).toEqual(["Sift can't write there."]);
		expect(words(host.querySelector('#swap-receive-folder-error'))).toBe("Sift can't write there.");
	});

	it('is said by what was being started where nobody said why', async () => {
		refuse(new Error('down'));
		await draw({ way: 'exchange' });
		await chooseFolder();
		await pressStart();
		expect(alerts()).toEqual(["The exchange couldn't start."]);
	});
});
