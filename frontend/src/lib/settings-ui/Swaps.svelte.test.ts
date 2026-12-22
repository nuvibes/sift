/* Settings > Swaps: this install's device id and the tunnel a join goes through, then the ways to
   the lists that are on the Swaps page. */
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
		swapTunnels: waiting
	};
});
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: () => new Promise<never>(() => {})
}));
const went = vi.hoisted(() => ({ goto: vi.fn() }));
vi.mock('$app/navigation', () => ({ goto: went.goto }));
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

it('draws the device id and the tunnel, then the ways to the Swaps page', () => {
	drawn = mount(Swaps, { target: document.body });
	flushSync();

	const groups = [...document.querySelectorAll('section.group h2')].map((one) =>
		one.textContent?.trim()
	);

	expect(groups).toEqual([COPY.deviceId.heading, COPY.tunnels.heading, COPY.page.heading]);

	/* The old addresses of the two lists still land on a row, which opens the list. */
	for (const [id, to] of [
		['swaps.partners', '/swap#devices'],
		['swaps.past', '/swap#past']
	]) {
		document.getElementById(id)?.querySelector('button')?.click();
		expect(went.goto).toHaveBeenLastCalledWith(to);
	}
});
