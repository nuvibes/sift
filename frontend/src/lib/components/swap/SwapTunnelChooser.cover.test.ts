/* A tunnel chosen for a swap: the default first on both sides, and a choice for this swap alone. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import SwapTunnelChooser from './SwapTunnelChooser.svelte';

const mocks = vi.hoisted(() => ({
	save: vi.fn(),
	open: vi.fn(),
	stored: new Map<string, unknown>()
}));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	swapTunnels: async () => [
		{ id: 't1', name: 'harbor', can_host: true, endpoint: null },
		{ id: 't2', name: 'ridge', can_host: true, endpoint: null },
		{ id: 't3', name: 'quay', can_host: false, endpoint: null }
	]
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: async () => mocks.stored,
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
	mocks.stored.clear();
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

beforeEach(() => void mocks.save.mockResolvedValue(undefined));

async function draw(side: 'host' | 'guest', first = 't1') {
	const props = reactiveProps({ side, value: '' });
	drawn = mount(SwapTunnelChooser, { target: document.body, props }) as Record<string, unknown>;
	await settle();
	expect(props.value).toBe(first);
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

it.each(['host', 'guest'] as const)('offers the default for swaps first to a %s', async (side) => {
	mocks.stored.set('swap.default_tunnel', 't2');

	await draw(side, 't2');

	expect(document.querySelector('.passed')).toBeNull();
});

it('passes over a default that cannot start a swap, and says which tunnel is selected', async () => {
	mocks.stored.set('swap.default_tunnel', 't3');

	await draw('host', 't1');

	expect(words(document.querySelector('.passed')!)).toBe(
		"Your default tunnel, quay, can't start a swap, so harbor is selected."
	);
});

it('joins through a default that cannot start a swap', async () => {
	mocks.stored.set('swap.default_tunnel', 't3');

	await draw('guest', 't3');

	expect(document.querySelector('.passed')).toBeNull();
});

it('is for this one swap where it joins: the default is set in Settings', async () => {
	const props = await draw('guest');

	await choose('ridge');

	expect(props.value).toBe('t2');
	expect(mocks.save).not.toHaveBeenCalled();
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
