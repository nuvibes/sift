/* A tunnel chosen for a swap: kept for the next join by a guest, and by nobody else. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import SwapTunnelChooser from './SwapTunnelChooser.svelte';

const mocks = vi.hoisted(() => ({ save: vi.fn(), open: vi.fn() }));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	swapTunnels: async () => [
		{ id: 't1', name: 'harbor', can_host: true, endpoint: null },
		{ id: 't2', name: 'ridge', can_host: true, endpoint: null }
	]
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: async () => new Map(),
	saveSettings: mocks.save
}));
vi.mock('$lib/settings-ui/settings-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings-view')>()),
	openSettings: mocks.open
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

beforeEach(() => void mocks.save.mockResolvedValue(undefined));

async function draw(side: 'host' | 'guest') {
	const props = reactiveProps({ side, value: '' });
	drawn = mount(SwapTunnelChooser, { target: document.body, props }) as Record<string, unknown>;
	await settle();
	expect(props.value).toBe('t1');
	return props;
}

async function choose(name: string) {
	pressWithMouse(document.querySelector('[aria-label="Tunnel"]')!);
	flushSync();
	pressWithMouse(
		[...document.querySelectorAll('.ui-select-item')].find((one) => words(one).includes(name))!
	);
	await settle();
}

it("is offered first at a guest's next join", async () => {
	const props = await draw('guest');

	await choose('ridge');

	expect(props.value).toBe('t2');
	expect(mocks.save.mock.calls).toEqual([[{ 'swap.guest_tunnel': 't2' }]]);
});

it('stays chosen where it could not be kept', async () => {
	mocks.save.mockRejectedValue(new Error('no'));
	const props = await draw('guest');

	await choose('ridge');

	expect(props.value).toBe('t2');
});

it('is for this one swap where it hosts', async () => {
	const props = await draw('host');

	await choose('ridge');

	expect(props.value).toBe('t2');
	expect(mocks.save).not.toHaveBeenCalled();
});

it('leads to the tunnels in Settings', async () => {
	await draw('host');

	document
		.querySelector<HTMLButtonElement>('[aria-label="Open the tunnels in Sites and Tunnels"]')!
		.click();

	expect(mocks.open.mock.calls).toEqual([['sites', 'sites.tunnels']]);
});
