// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Wall from './+page.svelte';
import { PEOPLE_PER_PAGE, people } from '$lib/people/people.svelte';
import { MEASURED, SHORT, wallHarness } from '$lib/design/testing-walls';
import { session } from '$lib/shell/session.svelte';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';

const NAMED = MEASURED;

const server = vi.hoisted(() => ({ asks: [] as Record<string, unknown>[], whole: 0, held: false }));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/people') }));
const router = vi.hoisted(() => ({ replaced: [] as string[] }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			const query = options?.query ?? {};
			if (path !== '/people' || query.prefix) return { items: [], total: 0, limit: 50, offset: 0 };
			server.asks.push(query);
			if (server.held) return new Promise(() => {});
			const named = String(query.from ?? '');
			const offset = named ? Number(named.replace('one', '')) : Number(query.offset ?? 0);
			const limit = Number(query.limit ?? 24);
			return {
				items: Array.from(
					{ length: Math.max(0, Math.min(limit, server.whole - offset)) },
					(_x, index) => ({
						id: `one${offset + index}`,
						name: `Model ${offset + index}`,
						cover_asset_id: 'cover1',
						cover_at_ms: 4200,
						art: 'stamp',
						cover_upload_id: null,
						icon: null,
						site_url: null,
						notes: null,
						asset_count: 3,
						people_count: 0,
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

const { wall, measuredWall, leave } = wallHarness(Wall, { server, router, at }, people);

beforeEach(() => {
	people.sort = 'largest';
	server.held = false;
});

describe('the People wall asks for its first page once', () => {
	it('trims the page it holds when the first card is measured, and asks nothing more', async () => {
		server.whole = SHORT;
		await measuredWall('/people');
		expect(server.asks.map((ask) => [Number(ask.offset), Number(ask.limit)])).toEqual([
			[0, PEOPLE_PER_PAGE]
		]);
	});

	it('asks at the measured size on the next visit, and only once', async () => {
		server.whole = SHORT;
		await measuredWall('/people');
		leave();
		await wall('/people');
		expect(server.asks.map((ask) => Number(ask.limit))).toEqual([MEASURED]);
	});

	it('keeps the place a cold link names when the first card measures, and asks once', async () => {
		const host = await measuredWall(`/people?from=one${NAMED}`);
		expect(server.asks).toHaveLength(1);
		expect(server.asks[0].from).toBe(`one${NAMED}`);
		expect(host.textContent).toContain(`Model ${NAMED}`);
		expect(window.location.search).toBe(`?from=one${NAMED}&near=${NAMED}`);
	});
});

describe('the People wall hands each card its cover moment', () => {
	it("puts the row's moment and token on the cover's address", async () => {
		const host = await wall('/people');
		const src = host.querySelector('img.picture')?.getAttribute('src') ?? '';
		expect(src).toMatch(/\?v=stamp\.cover1\.4200$/);
	});
});

describe('the People wall tells the bar it has drawn', () => {
	it('publishes its count once its first page lands, so the Filter numbers are asked ahead', async () => {
		server.whole = SHORT;
		await measuredWall('/people');
		expect(screenBar.tools.count, 'the Filter panel would wait for its hover').toBe(SHORT);
	});
});

describe('the People wall while its first page is coming', () => {
	it('says nothing at its foot, not that there are no people', async () => {
		server.held = true;
		const host = await wall('/people');
		expect(host.querySelector('.where'), 'no pager drawn').not.toBeNull();
		expect(host.querySelector('.where')?.textContent?.trim()).toBe('');
	});
});

describe('the People wall when a search finds nobody', () => {
	afterEach(() => (session.viewer = undefined));

	async function searchedFor(words: string) {
		session.viewer = { id: 'u1', role: 'admin' } as typeof session.viewer;
		server.whole = SHORT;
		const host = await wall(`/people?q=${words}`);
		await vi.waitFor(() => expect(host.textContent).toContain('No matches for "'));
		return host;
	}

	it('draws no strip at its foot when no name is close', async () => {
		const host = await searchedFor('zzqqnothing');
		expect(host.querySelector('.prompt')).toBeNull();
	});

	it('asks whether it is another name when one is close', async () => {
		const host = await searchedFor('Modle');
		expect(host.querySelector('.prompt')?.textContent).toContain('another name for someone');
	});
});
