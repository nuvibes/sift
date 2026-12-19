/* Settings > Swaps: this install's device id, the devices met and the tunnel a join goes through,
   then the swaps that have ended, last. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Swaps from './Swaps.svelte';
import { COPY } from './Swaps.search';

/* Nothing answers: each group draws its own heading before anything comes back. */
vi.mock('$lib/components/swap/swap', async (importOriginal) => {
	const waiting = () => new Promise<never>(() => {});
	return {
		...(await importOriginal<typeof import('$lib/components/swap/swap')>()),
		swapDevice: waiting,
		swapPartners: waiting,
		swapTunnels: waiting,
		pastSwaps: waiting
	};
});
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: () => new Promise<never>(() => {})
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api/client', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/api/client')>();
	return { ...actual, api: { ...actual.api, get: () => new Promise<never>(() => {}) } };
});

let drawn: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

it('draws the device id, the devices met and the tunnel first, and the past swaps last', () => {
	drawn = mount(Swaps, { target: document.body });
	flushSync();

	const groups = [...document.querySelectorAll('section.group h2')].map((one) =>
		one.textContent?.trim()
	);

	expect(groups).toEqual([
		COPY.deviceId.heading,
		COPY.partners.heading,
		COPY.tunnels.heading,
		COPY.past.heading
	]);
});
