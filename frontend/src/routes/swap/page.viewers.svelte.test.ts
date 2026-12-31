/* The Swaps page by who reads it: an admin's doors and lists, a guest's way to ask and their
   requests, and the way back from one door. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	admin: true,
	url: new URL('http://sift.local/swap')
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/state', () => ({
	page: {
		state: {},
		get url() {
			return held.url;
		}
	}
}));
vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return held.admin;
		}
	}
}));
/* Each list and each door's form has its own tests: here only which are drawn, and in what order. */
const stand = vi.hoisted(() => (name: string) => async () => {
	const { default: Named } = await import('./Named.test.svelte');
	return { default: (anchor: never) => Named(anchor, { name } as never) };
});
vi.mock('$lib/components/swap/SwapRequests.svelte', stand('requests'));
vi.mock('$lib/components/swap/SwapsRunning.svelte', stand('running'));
vi.mock('$lib/components/swap/SwapPartners.svelte', stand('devices'));
vi.mock('$lib/components/swap/PastSwaps.svelte', stand('past'));
vi.mock('$lib/components/swap/StartSwap.svelte', stand('start'));
vi.mock('$lib/components/swap/JoinSwap.svelte', stand('join'));

import { pageTrail } from '$lib/components/shell/trail.svelte';
import { SWAPS_WORDS } from '$lib/swap/swaps-page';
import { goto } from '$app/navigation';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { swapMode } from '$lib/swap/mode.svelte';
import Page from './+page.svelte';

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	phoneWidth.yes = false;
	swapMode.leave();
});

async function draw(admin: boolean, address = '/swap'): Promise<HTMLElement> {
	held.admin = admin;
	held.url = new URL(address, 'http://sift.local');
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(Page, { target: host });
	for (let turn = 0; turn < 4; turn += 1) {
		await tick();
		flushSync();
	}
	return host;
}

const stoodIn = (drawn: HTMLElement) =>
	[...drawn.querySelectorAll<HTMLElement>('[data-stands-for]')].map((one) => one.dataset.standsFor);
const presses = (drawn: HTMLElement) =>
	[...drawn.querySelectorAll('button')].map((one) => one.textContent?.trim());

it('draws an admin the doors, then requests, in progress, devices and past Swaps', async () => {
	const drawn = await draw(true);
	expect(drawn.querySelector('h1')?.textContent).toContain(SWAPS_WORDS.title);
	expect(drawn.textContent).toContain(SWAPS_WORDS.lede);
	expect(presses(drawn)).toEqual(
		expect.arrayContaining(['Start a Swap', 'Join a Swap', 'Start an exchange'])
	);
	expect(stoodIn(drawn)).toEqual(['requests', 'running', 'devices', 'past']);
	expect(drawn.querySelector('a[href="/settings/swaps"]')?.textContent).toContain(
		SWAPS_WORDS.settings
	);
	expect(pageTrail.crumbs).toEqual([]);
});

it('draws an admin two rows on a phone, with the exchange inside each', async () => {
	phoneWidth.yes = true;
	const drawn = await draw(true);
	const ways = [...drawn.querySelectorAll<HTMLElement>('.way')];
	expect(ways.map((one) => one.querySelector('.way-words > span')?.textContent)).toEqual([
		SWAPS_WORDS.start,
		SWAPS_WORDS.join
	]);
	expect(drawn.querySelector('.doors')).toBeNull();
	ways[0].click();
	expect(goto).toHaveBeenLastCalledWith('/swap?door=start');
	ways[1].click();
	expect(goto).toHaveBeenLastCalledWith('/swap?door=join');
});

it.each([
	['join', 'Join an exchange instead', 'both-join'],
	['both-join', 'Join a Swap instead', 'join']
])('has the other way to join under %s on a phone', async (door, says, to) => {
	const other = (drawn: HTMLElement) =>
		[...drawn.querySelectorAll('button')].find((one) => one.textContent?.trim() === says);
	const drawn = await draw(true, `/swap?door=${door}`);
	expect(other(drawn), 'a wide window has a door for each').toBeUndefined();
	phoneWidth.yes = true;
	await tick();
	other(drawn)!.click();
	expect(goto).toHaveBeenLastCalledWith(`/swap?door=${to}`, { replaceState: true });
});

it('draws a guest how to ask and their requests, and no door', async () => {
	const drawn = await draw(false);
	expect(drawn.textContent).toContain(SWAPS_WORDS.guestLede);
	expect(drawn.textContent).toContain(SWAPS_WORDS.ask.how);
	expect(drawn.textContent).toContain(SWAPS_WORDS.ask.next);
	expect(stoodIn(drawn)).toEqual(['requests']);
	/* In the columns an admin's lists stand in, so the two halves share the page's width. */
	expect(drawn.querySelector('.sections > .running')?.textContent).toContain(SWAPS_WORDS.ask.how);
	expect(drawn.querySelector('.sections > .asked [data-stands-for="requests"]')).not.toBeNull();
	expect(presses(drawn)).not.toContain('Start a Swap');
	expect(drawn.querySelector('a[href="/settings/swaps"]')).toBeNull();
});

it('starts a guest picking what to ask for from a phone', async () => {
	const ask = (drawn: HTMLElement) =>
		[...drawn.querySelectorAll('button')].find((one) =>
			one.textContent?.includes(SWAPS_WORDS.ask.heading)
		);
	expect(ask(await draw(false)), 'a wide window asks from the menus').toBeUndefined();
	phoneWidth.yes = true;
	await tick();
	ask(host)!.click();
	expect(swapMode.on).toBe(true);
	expect(goto).toHaveBeenCalledWith('/browse');
});

it('opens no door for a guest whatever the address asks for', async () => {
	const drawn = await draw(false, '/swap?door=start');
	expect(stoodIn(drawn)).toEqual(['requests']);
});

it('gives one door a way back to the page', async () => {
	const drawn = await draw(true, '/swap?door=start');
	expect(stoodIn(drawn)).toEqual(['start']);
	expect(drawn.textContent).not.toContain(SWAPS_WORDS.lede);
	expect(pageTrail.crumbs).toEqual([
		{ label: SWAPS_WORDS.title, href: '/swap' },
		{ label: SWAPS_WORDS.start }
	]);
});
