/* A tunnel chosen for a swap: the default first on both sides, and a choice for this swap alone. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import SwapTunnelChooser from './SwapTunnelChooser.svelte';
import type { SwapTunnel } from './swap';

const mocks = vi.hoisted(() => ({
	save: vi.fn(),
	open: vi.fn(),
	tunnels: vi.fn(),
	settings: vi.fn(),
	stored: new Map<string, unknown>()
}));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	swapTunnels: mocks.tunnels
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: mocks.settings,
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

beforeEach(() => {
	mocks.save.mockResolvedValue(undefined);
	mocks.settings.mockResolvedValue(mocks.stored);
	mocks.tunnels.mockResolvedValue([
		{ id: 't1', name: 'harbor', can_host: true, endpoint: null },
		{ id: 't2', name: 'ridge', can_host: true, endpoint: null },
		{ id: 't3', name: 'quay', can_host: false, endpoint: null }
	]);
});

async function draw(side: 'host' | 'guest', first = 't1', more: Record<string, unknown> = {}) {
	const props = reactiveProps({ side, value: '', tunnels: null as SwapTunnel[] | null, ...more });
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
		"Your default tunnel, quay, can't start a Swap, so harbor is selected."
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

it('says which tunnels there are before the default is read, and selects one only then', async () => {
	let answer: (stored: Map<string, unknown>) => void = () => {};
	mocks.settings.mockReturnValue(new Promise((done) => (answer = done)));
	const props = await draw('host', '');
	expect(props.tunnels).toHaveLength(3);

	answer(new Map([['swap.default_tunnel', 't2']]));
	await settle();
	expect(props.value).toBe('t2');
});

it.each(['host', 'guest'] as const)(
	'offers the tunnels where the default could not be read (%s)',
	async (side) => {
		mocks.settings.mockRejectedValue(new Error('away'));
		const problem = vi.fn();
		await draw(side, 't1', { onproblem: problem });
		expect(problem).not.toHaveBeenCalled();
	}
);

it('leads to the tunnels in Settings', async () => {
	await draw('host');

	document
		.querySelector<HTMLButtonElement>('[aria-label="Open the tunnels in Sites and Tunnels"]')!
		.click();

	expect(mocks.open.mock.calls).toEqual([['sites', 'sites.tunnels']]);
});
