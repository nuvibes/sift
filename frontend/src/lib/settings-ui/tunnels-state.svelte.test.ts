// SPDX-License-Identifier: AGPL-3.0-or-later
/* The tunnels store: which way out a Site takes, what each control sends, and what a refusal
 * says. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { settingChanges } from '$lib/library/changes.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import {
	addressOf,
	addressPhrase,
	DIRECT,
	Tunnels,
	type SiteChoice,
	type Tunnel
} from './tunnels-state.svelte';

const tunnel = (over: Partial<Tunnel> = {}): Tunnel =>
	({
		id: 't1',
		name: 'Harbor',
		enabled: true,
		up: true,
		endpoint: '192.0.2.4:51820',
		...over
	}) as Tunnel;

const site = (key: string): SiteChoice => ({ key, name: key.toUpperCase() }) as SiteChoice;

let answers: { tunnels: Tunnel[]; default: string; sites: Record<string, string> };

beforeEach(() => {
	answers = { tunnels: [tunnel()], default: DIRECT, sites: {} };
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/tunnels'
			? answers.tunnels
			: {
					default: answers.default,
					sites: answers.sites,
					available: [site('a'), site('b')]
				}) as never);
	for (const verb of ['post', 'put', 'patch', 'del'] as const) {
		vi.spyOn(api, verb).mockResolvedValue(undefined as never);
	}
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function loaded(): Promise<Tunnels> {
	const store = new Tunnels();
	await store.load();
	return store;
}

describe('the way out a Site takes', () => {
	it("is its own choice, else the default, else this machine's connection", async () => {
		answers.default = 't1';
		answers.sites = { b: DIRECT };
		const store = await loaded();

		expect(store.tunnelFor('a')?.id).toBe('t1');
		expect(store.tunnelFor('b')).toBeNull();
		expect(store.tunneled.map((one) => one.site.key)).toEqual(['a']);
	});

	it('is known to be missing when its tunnel was removed', async () => {
		answers.default = 'gone';
		answers.sites = { a: 'gone-too', b: DIRECT };
		const store = await loaded();

		expect(store.isOrphaned('a')).toBe(true);
		expect(store.isOrphaned('b')).toBe(false);
		expect(store.isOrphaned('never-chosen')).toBe(false);
		expect(store.defaultIsOrphaned).toBe(true);
		expect(store.tunnelFor('a')).toBeNull();
		expect(store.tunneled).toEqual([]);
	});
});

describe('the address beside a tunnel', () => {
	it('is shown only while the tunnel is up', () => {
		expect(addressOf(tunnel())).toBe('192.0.2.4:51820');
		expect(addressOf(tunnel({ up: false }))).toBeNull();
	});

	it('is worded for now and for then', () => {
		expect(addressPhrase('Harbor')).toBe('the address of the VPN server Harbor is connected to');
		expect(addressPhrase('Harbor', 'then')).toBe(
			'the address of the VPN server Harbor was connected to'
		);
	});
});

describe('what each control sends', () => {
	it('sends one request for each, then reads the list again', async () => {
		const store = new Tunnels();
		const one = tunnel();

		expect(await store.add('Harbor', 'a configuration')).toBeUndefined();
		await store.start(one);
		await store.stop(one);
		await store.stop(one, true);
		await store.replaceConfig(one, 'another');
		await store.rename(one, 'Quay');
		await store.route('a', 't1');
		await store.clearRoute('a');
		await store.remove(one);

		expect(vi.mocked(api.post).mock.calls).toEqual([
			['/tunnels', { body: { name: 'Harbor', config: 'a configuration' } }],
			['/tunnels/t1/start', { body: {} }],
			['/tunnels/t1/stop', { body: { now: false } }],
			['/tunnels/t1/stop', { body: { now: true } }],
			['/tunnels/t1/config', { body: { config: 'another' } }]
		]);
		expect(api.patch).toHaveBeenCalledWith('/tunnels/t1', { body: { name: 'Quay' } });
		expect(api.put).toHaveBeenCalledWith('/download-routes/a', { body: { route: 't1' } });
		expect(vi.mocked(api.del).mock.calls).toEqual([['/download-routes/a'], ['/tunnels/t1']]);
		expect(vi.mocked(api.get).mock.calls.filter(([path]) => path === '/tunnels')).toHaveLength(9);
		expect(store.busy).toBe(false);
	});

	it("answers a refusal in the server's words, or that Sift could not be reached", async () => {
		vi.mocked(api.post).mockRejectedValueOnce(
			new ApiError(400, 'bad', 'That is not a configuration')
		);
		vi.mocked(api.del).mockRejectedValueOnce(new TypeError('dropped'));
		const store = new Tunnels();

		expect(await store.add('Harbor', 'x')).toBe('That is not a configuration');
		expect(await store.remove(tunnel())).toBe(UNREACHABLE);
		expect(store.busy).toBe(false);
		expect(api.get).not.toHaveBeenCalled();
	});

	it('says why the list could not be read, and clears it once it can', async () => {
		vi.mocked(api.get).mockRejectedValueOnce(new TypeError('dropped'));
		const store = await loaded();
		expect(store.problem).toBe(UNREACHABLE);
		expect(store.loaded).toBe(true);

		await store.load();
		expect(store.problem).toBeNull();
	});
});

describe('watching a tunnel come up', () => {
	it('reads again only while one is switched on and not yet carrying', async () => {
		vi.useFakeTimers();
		answers.tunnels = [tunnel({ up: false })];
		const store = await loaded();
		const reads = () =>
			vi.mocked(api.get).mock.calls.filter(([path]) => path === '/tunnels').length;
		expect(store.settling).toBe(true);

		const stop = store.watch(1000);
		store.watch(1000);
		answers.tunnels = [tunnel({ up: true })];
		await vi.advanceTimersByTimeAsync(1000);
		expect(reads()).toBe(2);
		expect(store.settling).toBe(false);
		await vi.advanceTimersByTimeAsync(3000);
		expect(reads()).toBe(2);

		stop();
		answers.tunnels = [tunnel({ up: false })];
		await store.load();
		await vi.advanceTimersByTimeAsync(5000);
		expect(reads()).toBe(3);
	});

	it('reads again when a setting moves in another window', async () => {
		const store = new Tunnels();
		const stop = $effect.root(() => store.follow());
		flushSync();

		settingChanges.changed();
		flushSync();

		expect(api.get).toHaveBeenCalledWith('/tunnels');
		stop();
	});
});
