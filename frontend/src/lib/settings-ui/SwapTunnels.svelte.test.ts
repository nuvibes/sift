/* Settings > Swaps > Tunnels: the default tunnel for a swap, chosen here and said when it cannot
   be used. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { SettingSection } from '$lib/settings-ui/settings';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../test-setup';
import SwapTunnels from './SwapTunnels.svelte';
import { COPY as SWAPS } from './Swaps.search';
import { Tunnels, type Tunnel } from './tunnels-state.svelte';

const fetchSettings = vi.fn<() => Promise<SettingSection[]>>();
const saveSettings = vi.fn<(values: Record<string, unknown>) => Promise<void>>();
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: () => fetchSettings(),
	saveSettings: (values: Record<string, unknown>) => saveSettings(values)
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

function defaultIs(value: string) {
	fetchSettings.mockResolvedValue([
		{
			name: 'Privacy',
			settings: [{ key: 'swap.default_tunnel', value }]
		} as unknown as SettingSection
	]);
}

const tunnel = (id: string, name: string, can_host: boolean | null) =>
	({ id, name, can_host }) as unknown as Tunnel;

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	saveSettings.mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(items: Tunnel[]) {
	const tunnels = new Tunnels();
	tunnels.items = items;
	drawn = mount(SwapTunnels, { target: host, props: { tunnels } });
	flushSync();
	await vi.waitFor(() => expect(fetchSettings).toHaveBeenCalled());
	await settle();
}

async function choose(name: string) {
	pressWithMouse(document.querySelector(`[aria-label="${SWAPS.tunnels.usual.name}"]`)!);
	flushSync();
	pressWithMouse(
		[...document.querySelectorAll('.ui-select-item')].find((one) => words(one).includes(name))!
	);
	await settle();
}

it('says what the default is for, and names the tunnel chosen', async () => {
	defaultIs('t1');
	await draw([tunnel('t1', 'Harbor exit', true), tunnel('t2', 'Old config', false)]);
	expect(host.querySelector('[id="swaps.tunnels"]')).not.toBeNull();
	expect(host.querySelector('[id="swaps.default_tunnel"]')).not.toBeNull();
	const text = words(host);
	expect(text).toContain('Set the default tunnel used for a Swap.');
	expect(text).toContain(SWAPS.tunnels.usual.name);
	expect(text).toContain('Harbor exit');
	expect(host.querySelector('[role="status"]')).toBeNull();
});

it('saves the tunnel chosen as the default for every swap', async () => {
	defaultIs('');
	await draw([tunnel('t1', 'Harbor exit', true), tunnel('t2', 'Ridge', true)]);

	await choose('Ridge');

	expect(saveSettings.mock.calls).toEqual([[{ 'swap.default_tunnel': 't2' }]]);
	expect(words(host)).toContain('Ridge');
});

it('says so when the choice could not be saved, and keeps the one before', async () => {
	defaultIs('t1');
	saveSettings.mockRejectedValue(new Error('no'));
	await draw([tunnel('t1', 'Harbor exit', true), tunnel('t2', 'Ridge', true)]);

	await choose('Ridge');

	expect(words(host)).toContain(SWAPS.tunnels.usual.cannotSave);
	expect(words(host.querySelector('[aria-label="Default tunnel"]')!)).toContain('Harbor exit');
});

it('says when the default cannot start a swap, and when it was deleted', async () => {
	defaultIs('t2');
	await draw([tunnel('t1', 'Harbor exit', true), tunnel('t2', 'Old config', false)]);
	expect(words(host)).toContain(SWAPS.tunnels.usual.cannotHost('Old config'));
	if (drawn) unmount(drawn);
	drawn = null;
	host.innerHTML = '';
	defaultIs('gone-id');
	await draw([tunnel('t1', 'Harbor exit', true)]);
	expect(words(host)).toContain(SWAPS.tunnels.usual.gone);
});

it("never says the tunnel was deleted when the list of tunnels couldn't be read", async () => {
	defaultIs('t1');
	const tunnels = new Tunnels();
	tunnels.problem = 'No answer.';
	drawn = mount(SwapTunnels, { target: host, props: { tunnels } });
	flushSync();
	await vi.waitFor(() => expect(words(host)).toContain(SWAPS.tunnels.usual.unread));
	expect(words(host)).not.toContain(SWAPS.tunnels.usual.gone);
});

it('is reached at its home on Swaps by every address it was ever linked by', async () => {
	const { resolveAddress } = await import('./sections');
	for (const [section, key] of [
		['sites', 'sites.swap_join'],
		['sites', 'swap.guest_tunnel'],
		['privacy', 'swap.guest_tunnel'],
		['swaps', 'swaps.join_tunnel'],
		['privacy', 'swap.default_tunnel']
	]) {
		expect(resolveAddress(section, key)).toEqual({
			section: 'swaps',
			key: 'swaps.default_tunnel'
		});
	}
	expect(resolveAddress('sites', 'sites.swap_tunnels')).toEqual({
		section: 'swaps',
		key: 'swaps.tunnels'
	});
});
