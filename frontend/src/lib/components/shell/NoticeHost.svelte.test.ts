// SPDX-License-Identifier: AGPL-3.0-or-later
/* The facts the layout offers a Notice for, who is told, and where each one leads. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	goto: vi.fn(),
	openSettings: vi.fn(),
	seenFor: vi.fn(),
	markSeen: vi.fn(),
	tunnels: vi.fn(),
	semantic: vi.fn()
}));
vi.mock('$app/navigation', () => ({
	goto: mocks.goto,
	pushState: vi.fn(),
	replaceState: vi.fn(),
	afterNavigate: vi.fn()
}));
vi.mock('$lib/settings-ui/settings-view', async (original) => ({
	...(await original<Record<string, unknown>>()),
	openSettings: mocks.openSettings
}));
vi.mock('$lib/shell/interface-state.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	seenFor: mocks.seenFor,
	markSeen: mocks.markSeen
}));
vi.mock('$lib/components/swap/swap', async (original) => ({
	...(await original<Record<string, unknown>>()),
	swapTunnels: mocks.tunnels
}));
vi.mock('$lib/search/semantic.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	semanticStatus: mocks.semantic
}));

import { words } from '$lib/design/testing.svelte';
import { imports } from '$lib/library/imports.svelte';
import { session } from '$lib/shell/session.svelte';
import SwapDrawer from '$lib/swap/SwapDrawer.svelte';
import { swapMode } from '$lib/swap/mode.svelte';
import { dialogs } from '$lib/tips/dialogs.svelte';
import { NOTICE_WORDS } from '$lib/tips/notice-words';
import { notices } from '$lib/tips/notices.svelte';
import { noServerAt } from '../../../test-setup';
import NoticeHost from './NoticeHost.svelte';

// The swap drawer reads the default tunnel, which nothing here waits for.
noServerAt('/api/settings');

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let waiting: string[] = [];

beforeEach(() => {
	for (const one of Object.values(mocks)) one.mockReset();
	mocks.seenFor.mockResolvedValue(null);
	mocks.tunnels.mockResolvedValue([]);
	mocks.semantic.mockResolvedValue({ switch: null });
	waiting = [];
	swapMode.leave();
	vi.spyOn(imports, 'sitesWaiting', 'get').mockImplementation(() =>
		waiting.map((name) => ({ key: name, name, downloads: 1 }))
	);
	session.viewer = { role: 'admin' } as never;
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	while (notices.showing) notices.withdraw(notices.showing.id);
	session.viewer = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(NoticeHost, { target: host });
	for (let turn = 0; turn < 10; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function press(label: string): Promise<void> {
	await vi.waitFor(() => {
		flushSync();
		expect(words(document.body)).toContain(label);
	});
	[...document.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => words(one) === label)
		?.click();
	flushSync();
}

describe('a Site waiting for Cookies', () => {
	it('is told with the way to the Downloads page, and marked seen by the press', async () => {
		waiting = ['Sunhollow'];
		await draw();
		expect(notices.showing?.sentence).toBe(
			'Sunhollow needs your cookies before its downloads can start.'
		);
		await press(NOTICE_WORDS.cookiesWaiting.action);
		expect(mocks.goto).toHaveBeenCalledWith('/downloads?show=needs');
		expect(mocks.markSeen).toHaveBeenCalledWith('notice.cookies_waiting', 'seen');
		expect(notices.showing).toBeNull();
	});

	it('waits while a dialog is open, and is told once the dialog closes', async () => {
		waiting = ['Sunhollow'];
		await draw();
		expect(document.querySelector('[data-testid="notice"]')).not.toBeNull();
		const close = dialogs.opened(document.createElement('div'));
		flushSync();
		expect(document.querySelector('[data-testid="notice"]')).toBeNull();
		close();
		flushSync();
		expect(document.querySelector('[data-testid="notice"]')).not.toBeNull();
		expect(mocks.markSeen).not.toHaveBeenCalled();
	});

	it('counts several Sites', async () => {
		waiting = ['Sunhollow', 'Tidewater'];
		await draw();
		expect(notices.showing?.sentence).toBe(
			'2 Sites need your cookies before their downloads can start.'
		);
	});
});

describe('new Smart Search models', () => {
	const offered = (target: string, under_way = false) =>
		mocks.semantic.mockResolvedValue({ switch: { target, under_way } });

	it('are told once for each model, whatever its name is written with', async () => {
		offered('maker/model v2:large');
		await draw();
		await press(NOTICE_WORDS.modelsChanged.action);
		expect(mocks.openSettings).toHaveBeenCalledWith('semantic', 'semantic.switch');
		expect(mocks.markSeen).toHaveBeenCalledWith('notice.models_changed', 'maker-model-v2-large');
	});

	it('are not told while the switch is under way, or where the answer cannot be read', async () => {
		offered('v2', true);
		await draw();
		expect(notices.showing).toBeNull();
		void unmount(drawn!);
		mocks.semantic.mockRejectedValue(new Error('no'));
		await draw();
		expect(notices.showing).toBeNull();
	});
});

describe("beside swap mode's drawer", () => {
	it('the drawer alone says a tunnel is missing, once, with one press to add one', async () => {
		/* The first swap's tour holds every Notice back by itself. */
		mocks.seenFor.mockImplementation(async (tip: string) =>
			tip.startsWith('tour.') ? 'seen' : null
		);
		swapMode.enter();
		const drawer = mount(SwapDrawer, {
			target: document.body.appendChild(document.createElement('div'))
		});
		await draw();
		await vi.waitFor(() => {
			flushSync();
			expect(words(document.body)).toContain("You don't have a tunnel yet");
		});
		expect(words(document.body).split('goes through a tunnel')).toHaveLength(2);
		const presses = [...document.querySelectorAll('button')].filter(
			(one) => words(one) === 'Open Sites and Tunnels settings'
		);
		expect(presses).toHaveLength(1);
		expect(document.querySelector('[data-testid="notice"]')).toBeNull();
		void unmount(drawer);
	});

	it('a Notice waits, so none covers the drawer, and is told once the mode is left', async () => {
		waiting = ['Sunhollow'];
		swapMode.enter();
		await draw();
		expect(notices.showing).not.toBeNull();
		expect(document.querySelector('[data-testid="notice"]')).toBeNull();
		expect(mocks.markSeen).not.toHaveBeenCalled();
		swapMode.leave();
		flushSync();
		expect(document.querySelector('[data-testid="notice"]')).not.toBeNull();
	});
});

it('tells nobody but an admin, and asks nothing for them', async () => {
	session.viewer = { role: 'guest' } as never;
	waiting = ['Sunhollow'];
	await draw();
	expect(notices.showing).toBeNull();
	expect(mocks.semantic).not.toHaveBeenCalled();
});
