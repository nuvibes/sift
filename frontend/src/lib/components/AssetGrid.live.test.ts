import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { arrivals, assetState, libraryChanges } from '$lib/library/changes.svelte';
import { vault } from '$lib/shell/vault.svelte';
import { LOOP_SOURCE, type RowSource } from '$lib/grid/grid.svelte';
import { mini } from '$lib/player/mini.svelte';

const UNANCHORED: RowSource = { ...LOOP_SOURCE, anchored: false };

const asked = vi.hoisted(() => ({ queries: [] as Record<string, unknown>[] }));
const hold = vi.hoisted(() => ({ open: null as null | (() => void), offset: 0 }));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets' || path === '/loops') {
				asked.queries.push({ path, ...(options?.query ?? {}) });
				if (hold.open) await new Promise<void>((go) => (hold.open = go));
				return {
					items: [
						{
							id: 'one',
							media_type: 'video',
							width: 1920,
							height: 1080,
							duration_ms: 4000,
							thumb: true,
							favorite: false,
							rating: 0,
							concealed: false,
							shared: false
						}
					],
					total: 1,
					limit: 50,
					offset: hold.offset,
					complete: true
				};
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async (path: string) => {
			if (path === '/vault/unlock') return { unlocked: true, pin_set: true };
			return undefined;
		}),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return at.url;
		}
	}
}));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let visible = true;

function looking(now: boolean): void {
	visible = now;
	document.dispatchEvent(new Event('visibilitychange'));
}

beforeEach(() => {
	visible = true;
	Object.defineProperty(document, 'visibilityState', {
		configurable: true,
		get: () => (visible ? 'visible' : 'hidden')
	});
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	asked.queries = [];
	hold.open = null;
});

async function grid(extra: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here', ...extra }
	});
	await settle();
	asked.queries = [];
}

async function settle() {
	flushSync();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
}

describe('a change that arrives while this window is behind another one', () => {
	it('re-reads immediately when the window is in front', async () => {
		await grid();

		libraryChanges.changed();
		await settle();

		expect(asked.queries.length, 'a visible grid did not re-read at all').toBe(1);
	});

	it('asks for nothing while nobody can see it', async () => {
		await grid();
		looking(false);

		libraryChanges.changed();
		await settle();

		expect(asked.queries.length, 'a hidden window did work for no eyes').toBe(0);
	});

	it('and asks the moment it is looked at again', async () => {
		await grid();
		looking(false);
		libraryChanges.changed();
		await settle();

		looking(true);
		await settle();

		expect(asked.queries.length, 'the change was dropped rather than deferred').toBe(1);
	});

	it('owes one read however many changes arrived while it was away', async () => {
		await grid();
		looking(false);
		for (let ring = 0; ring < 5; ring += 1) libraryChanges.changed();
		arrivals.changed();
		await settle();

		looking(true);
		await settle();

		expect(asked.queries.length).toBe(1);
	});

	it('asks for nothing when nothing happened while it was away', async () => {
		await grid();
		looking(false);
		await settle();

		looking(true);
		await settle();

		expect(asked.queries.length).toBe(0);
	});
});

describe('how a catch-up asks for the page again', () => {
	it("asks for the wall's start from its top, so the newest files are in the one answer", async () => {
		await grid();

		libraryChanges.changed();
		await settle();

		expect(asked.queries.length, 'no catch-up was made at all').toBe(1);
		expect(asked.queries[0]).toMatchObject({ path: '/assets', offset: 0 });
		expect(asked.queries[0]).not.toHaveProperty('from');
	});

	it('does not anchor a wall whose source cannot resolve one', async () => {
		await grid({ source: UNANCHORED });

		libraryChanges.changed();
		await settle();

		expect(asked.queries.length, 'no catch-up was made at all').toBe(1);
		expect(asked.queries[0]).toMatchObject({ path: '/loops' });
		expect(asked.queries[0], 'an unanchored wall was asked for by anchor').not.toHaveProperty(
			'from'
		);
	});

	it('anchors a page opened at one of its rows, on files and on marks', async () => {
		for (const [source, path] of [
			[undefined, '/assets'],
			[LOOP_SOURCE, '/loops']
		] as const) {
			at.url = new URL('http://localhost/browse?from=one&near=40');
			hold.offset = 40;
			await grid(source ? { source } : {});
			libraryChanges.changed();
			await settle();
			at.url = new URL('http://localhost/browse');
			hold.offset = 0;

			expect(asked.queries.length, 'no catch-up was made at all').toBe(1);
			expect(asked.queries[0]).toMatchObject({ path, from: 'one', near: 40 });
			expect(asked.queries[0]).not.toHaveProperty('offset');
			await unmount(mounted!);
			mounted = null;
			host.remove();
		}
	});
});

describe('a catch-up while one is already out', () => {
	it('does not send a second, and sends it when the first lands', async () => {
		await grid();
		hold.open = () => {};

		libraryChanges.changed();
		await settle();
		expect(asked.queries.length, 'the first catch-up never went out').toBe(1);

		libraryChanges.changed();
		await settle();
		expect(asked.queries.length, 'a second went out while the first was still in flight').toBe(1);

		const go = hold.open;
		hold.open = null;
		go?.();
		await settle();
		await settle();

		expect(asked.queries.length, 'what was owed was dropped rather than deferred').toBe(2);
	});
});

describe('opening and shutting Hidden', () => {
	afterEach(async () => {
		if (vault.unlocked) await vault.lock();
		asked.queries = [];
	});

	it('unlocking asks once', async () => {
		await grid();

		expect(await vault.unlock('0000'), 'the unlock itself failed').toBeNull();
		await settle();

		expect(asked.queries.length, 'unlocking fired more than one read of the wall').toBe(1);
		expect(asked.queries[0]).toMatchObject({ path: '/assets' });
	});

	it('and shutting it again asks once, the same way', async () => {
		await grid();
		await vault.unlock('0000');
		await settle();
		asked.queries = [];

		await vault.lock();
		await settle();

		expect(asked.queries.length, 'locking did not re-read the wall exactly once').toBe(1);
		expect(asked.queries[0]).toMatchObject({ path: '/assets' });
	});
});

describe('a heart set elsewhere', () => {
	const hearted = {
		asset_id: 'elsewhere',
		favorite: true,
		rating: null,
		views: 0,
		o_count: 0,
		pinned: false
	};

	it('re-reads a wall whose question asks for hearts, so the file can join it', async () => {
		await grid({ query: { fav: 'yes' } });

		assetState.changed(hearted);
		await settle();

		expect(asked.queries.length, 'Favorites never asked again').toBe(1);
	});

	it('asks nothing of a wall a heart cannot move a file into', async () => {
		await grid();

		assetState.changed(hearted);
		await settle();

		expect(asked.queries.length).toBe(0);
	});

	it('asks nothing while the corner panel is open over the wall, and asks once it closes', async () => {
		await grid({ query: { fav: 'yes' } });
		mini.open({ id: 'playing', mediaType: 'video' }, { width: 1400, height: 900 });
		await settle();

		assetState.changed(hearted);
		await settle();
		expect(asked.queries.length, 'the wall reordered under the player').toBe(0);

		mini.close();
		await settle();
		expect(asked.queries.length, 'the held re-read was never made').toBe(1);
	});
});
