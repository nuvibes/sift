// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from 'node:fs';

import { beforeEach, describe, expect, it, vi } from 'vitest';
import Wall from './+page.svelte';
import { SITES_PER_PAGE, sites } from '$lib/people/people.svelte';
import { LAST_PAGE, MEASURED, SHORT, arrival, wallHarness } from '$lib/design/testing-walls';

const NAMED = LAST_PAGE;
const ARRIVAL = arrival('/sites', 'place', NAMED);

const server = vi.hoisted(() => ({ asks: [] as Record<string, unknown>[], whole: 0 }));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/sites') }));
const router = vi.hoisted(() => ({ replaced: [] as string[] }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			const query = options?.query ?? {};
			if (path !== '/sites') return { items: [], total: 0, limit: 50, offset: 0 };
			server.asks.push(query);
			const named = String(query.from ?? '');
			const offset = named ? Number(named.replace('place', '')) : Number(query.offset ?? 0);
			const limit = Number(query.limit ?? 24);
			return {
				items: Array.from(
					{ length: Math.max(0, Math.min(limit, server.whole - offset)) },
					(_x, index) => ({
						id: `place${offset + index}`,
						name: `Outlet ${offset + index}`,
						cover_asset_id: 'cover1',
						cover_at_ms: 4200,
						art: 'stamp',
						cover_upload_id: null,
						icon: null,
						site_url: null,
						notes: null,
						asset_count: 3,
						people_count: 7,
						counts: { people: 7 },
						o_count: 0,
						favorite: false,
						pinned: false,
						hidden: false,
						keep_local: false,
						rating: 0,
						record: null,
						shared: false,
						restricted: false
					})
				),
				total: server.whole,
				limit,
				offset
			};
		}),
		post: vi.fn(async () => undefined),
		put: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn((url: string) => {
		router.replaced.push(url);
		window.history.replaceState({}, '', url);
	})
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return at.url;
		}
	}
}));

const { wall, measuredWall, leave, press } = wallHarness(Wall, { server, router, at }, sites);

beforeEach(() => {
	sites.sort = 'largest';
});

describe('the Sites wall and the row in its address', () => {
	it('asks the server for the row the address names, not for an offset', async () => {
		const host = await wall(ARRIVAL);
		const first = server.asks[0];
		expect(first.from).toBe(`place${NAMED}`);
		expect(first.offset).toBeUndefined();
		expect(host.textContent).toContain(`Outlet ${NAMED}`);
	});

	it('leaves the address naming the page it is on, even the one it opened at', async () => {
		await measuredWall(ARRIVAL);
		await press('first');
		expect(window.location.search).toBe('');
		await press('last');
		expect(window.location.search).toBe(`?from=place${NAMED}&near=${NAMED}`);
	});

	it('never writes that row onto anything but the wall', async () => {
		await measuredWall(ARRIVAL);
		await press('first');
		for (const written of router.replaced) {
			expect(written.split('?')[0]).toBe('/sites');
		}
	});
});

describe('the Sites wall and the words in its address', () => {
	it('asks for the Sites the words name, with the words in the box', async () => {
		const host = await wall('/sites?q=outlet');
		expect(server.asks[0].prefix).toBe('outlet');
		expect(server.asks[0].anywhere, 'the words matched only the start of a name').toBe('true');
		expect((host.querySelector('input') as HTMLInputElement).value).toBe('outlet');
	});
});

it('passes no marks to the cards, because a Site tile already says which site it is', () => {
	const source = readFileSync('src/routes/sites/+page.svelte', 'utf8');

	expect(source).not.toContain('sites={');
	expect(source).not.toContain('markFor');
	expect(source).not.toContain('site-art.svelte');
});

it('says each figure on a Site card once: the files in words, the people as a figure', async () => {
	const host = await wall('/sites');
	const card = host.querySelector('.card');
	expect(card?.querySelector('.detail')?.textContent?.trim()).toBe('3 files');
	expect(card?.textContent?.match(/\b7\b/g) ?? []).toHaveLength(1);
	expect(card?.querySelector('[data-cell="people"] .figure')?.textContent?.trim()).toBe('7');
});

describe('the Sites wall asks for its first page once', () => {
	it('trims the page it holds when the first card is measured, and asks nothing more', async () => {
		server.whole = SHORT;
		await measuredWall('/sites');
		expect(server.asks.map((ask) => [Number(ask.offset), Number(ask.limit)])).toEqual([
			[0, SITES_PER_PAGE]
		]);
	});

	it('asks at the measured size on the next visit, and only once', async () => {
		server.whole = SHORT;
		await measuredWall('/sites');
		leave();
		await wall('/sites');
		expect(server.asks.map((ask) => Number(ask.limit))).toEqual([MEASURED]);
	});

	it('asks once for an anchored arrival: landing on the row it named asks nothing', async () => {
		await wall(`/sites?from=place${NAMED}`);
		expect(server.asks).toHaveLength(1);
		expect(server.asks[0].from).toBe(`place${NAMED}`);
	});
});

describe('the Sites wall hands each card its cover moment', () => {
	it("puts the row's moment and token on the cover's address", async () => {
		const host = await wall('/sites');
		const src = host.querySelector('img.picture')?.getAttribute('src') ?? '';
		expect(src).toMatch(/\?v=stamp\.cover1\.4200$/);
	});
});

describe('the Sites wall opened cold at a row', () => {
	it('keeps the place the link names when the first card measures, and asks once', async () => {
		await measuredWall(`/sites?from=place${NAMED}`);
		expect(server.asks).toHaveLength(1);
		expect(window.location.search).toBe(`?from=place${NAMED}&near=${NAMED}`);
	});
});
