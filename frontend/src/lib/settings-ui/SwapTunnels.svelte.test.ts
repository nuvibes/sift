/* Settings > Swaps > Tunnels: the tunnel a join dials through, said by name and opened on the swap
   screen. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import type { SettingSection } from '$lib/settings-ui/settings';
import { words } from '$lib/design/testing.svelte';
import SwapTunnels from './SwapTunnels.svelte';
import { COPY as SITES } from './Sites.search';
import { COPY as SWAPS } from './Swaps.search';
import { Tunnels, type Tunnel } from './tunnels-state.svelte';

const fetchSettings = vi.fn<() => Promise<SettingSection[]>>();
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: () => fetchSettings()
}));

const went = vi.hoisted(() => ({ to: [] as string[] }));
vi.mock('$app/navigation', () => ({
	goto: async (to: string) => {
		went.to.push(to);
	}
}));

function guestIs(value: string) {
	fetchSettings.mockResolvedValue([
		{
			name: 'Privacy',
			settings: [{ key: 'swap.guest_tunnel', value }]
		} as unknown as SettingSection
	]);
}

const tunnel = (id: string, name: string, can_host: boolean | null) =>
	({ id, name, can_host }) as unknown as Tunnel;

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	went.to = [];
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
});

async function draw(items: Tunnel[]) {
	const tunnels = new Tunnels();
	tunnels.items = items;
	drawn = mount(SwapTunnels, { target: host, props: { tunnels } });
	flushSync();
	await vi.waitFor(() => expect(fetchSettings).toHaveBeenCalled());
	await Promise.resolve();
	flushSync();
}

it('lists no tunnel a second time: whether one can host is said on its row in Tunnels', async () => {
	guestIs('');
	await draw([tunnel('t1', 'Harbor exit', true), tunnel('t2', 'Old config', false)]);
	expect(host.querySelector('[id="swaps.tunnels"]')).not.toBeNull();
	const text = words(host);
	expect(text).toContain(SWAPS.tunnels.join.name);
	expect(host.querySelector('details.more summary')?.textContent).toBe(
		'More about the tunnels a swap goes through'
	);
	expect(text).not.toContain(SITES.tunnels.hosting.can);
	expect(text).not.toContain(SITES.tunnels.hosting.cannot);
	expect(text).not.toContain('Which tunnels can host a swap');
});

it('names the tunnel a join goes through, and opens the swap screen to change it', async () => {
	guestIs('t1');
	await draw([tunnel('t1', 'Harbor exit', true)]);
	await vi.waitFor(() => expect(words(host)).toContain(SWAPS.tunnels.join.chosen('Harbor exit')));
	const open = host.querySelector<HTMLButtonElement>(
		`button[aria-label="${SWAPS.tunnels.join.openLabel}"]`
	);
	expect(open).not.toBeNull();
	open?.click();
	expect(went.to).toEqual(['/swap']);
});

it('says when the join has no tunnel yet, and when its tunnel was deleted', async () => {
	guestIs('');
	await draw([tunnel('t1', 'Harbor exit', true)]);
	expect(words(host)).toContain(SWAPS.tunnels.join.unchosen);
	if (drawn) unmount(drawn);
	host.innerHTML = '';
	guestIs('gone-id');
	await draw([tunnel('t1', 'Harbor exit', true)]);
	await vi.waitFor(() => expect(words(host)).toContain(SWAPS.tunnels.join.gone));
});

it("never says the tunnel was deleted when the list of tunnels couldn't be read", async () => {
	guestIs('t1');
	const tunnels = new Tunnels();
	tunnels.problem = 'No answer.';
	drawn = mount(SwapTunnels, { target: host, props: { tunnels } });
	flushSync();
	await vi.waitFor(() => expect(words(host)).toContain(SWAPS.tunnels.join.unread));
	expect(words(host)).not.toContain(SWAPS.tunnels.join.gone);
});

it('is reached at its home on Swaps by every address it was ever linked by', async () => {
	const { resolveAddress } = await import('./sections');
	for (const [section, key] of [
		['sites', 'sites.swap_join'],
		['sites', 'swap.guest_tunnel'],
		['privacy', 'swap.guest_tunnel']
	]) {
		expect(resolveAddress(section, key)).toEqual({ section: 'swaps', key: 'swaps.join_tunnel' });
	}
	expect(resolveAddress('sites', 'sites.swap_tunnels')).toEqual({
		section: 'swaps',
		key: 'swaps.tunnels'
	});
	guestIs('');
	await draw([]);
	expect(host.querySelector('[id="swaps.join_tunnel"]')).not.toBeNull();
});
