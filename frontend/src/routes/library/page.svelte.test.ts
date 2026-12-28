/* Library, the phone's list of every kind of thing. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const who = vi.hoisted(() => ({ admin: true }));

vi.mock('$lib/shell/session.svelte', () => ({
	session: {
		get isAdmin() {
			return who.admin;
		}
	}
}));

const server = vi.hoisted(() => ({
	totals: {} as Record<string, number>,
	asked: [] as unknown[],
	viewed: null as unknown[] | null,
	queues: null as unknown[] | null
}));

const opened = vi.hoisted(() => vi.fn());
vi.mock('$lib/player/asset-view', async (real) => ({
	...(await real<typeof import('$lib/player/asset-view')>()),
	openAsset: opened
}));

vi.mock('$lib/api/client', async (real) => {
	const actual = await real<typeof import('$lib/api/client')>();
	return {
		...actual,
		api: {
			...actual.api,
			get: async (path: string, options?: { query?: Record<string, unknown> }) => {
				server.asked.push([path, options]);
				if (options?.query?.viewed) {
					if (!server.viewed) throw new Error('not answering');
					return { items: server.viewed, total: null };
				}
				if (path === '/workbench') {
					if (!server.queues) throw new Error('not answering');
					return { queues: server.queues };
				}
				if (!(path in server.totals)) throw new Error('not answering');
				return { items: [], total: server.totals[path] };
			}
		}
	};
});

const { assetState, filesGone, libraryChanges } = await import('$lib/library/changes.svelte');
const { rail } = await import('$lib/components/shell/rail-state.svelte');
const { heldBoard } = await import('$lib/organize/organize.svelte');
const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const { vault, vaultPrompt } = await import('$lib/shell/vault.svelte');
const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	server.totals = {};
	server.asked = [];
	server.viewed = null;
	server.queues = null;
	heldBoard.found = null;
	rail.reset();
	opened.mockClear();
	phoneWidth.yes = false;
	vault.loaded = vault.unlocked = vault.pinSet = false;
	vi.restoreAllMocks();
});

function open(admin: boolean): HTMLAnchorElement[] {
	who.admin = admin;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	flushSync();
	return [...host.querySelectorAll<HTMLAnchorElement>('a.go')];
}

describe('the Library list', () => {
	it('keeps the plain list in the shipped order on a wide window, with no counts and no strip', async () => {
		server.totals = { '/people': 1470 };
		rail.placeBy('insights', 'people', 'before');
		const rows = open(true);

		expect(rows.map((row) => row.getAttribute('href')).slice(0, 3)).toEqual([
			'/recent',
			'/people',
			'/sites'
		]);
		await Promise.resolve();
		flushSync();
		expect(host!.querySelector('.count')).toBeNull();
		expect(server.asked).toEqual([]);
	});
	it('leads with Recently viewed, then draws every kind of thing, each a link to its screen', () => {
		const rows = open(true);

		expect(
			rows.map((row) => [row.getAttribute('href'), row.querySelector('.name')?.textContent])
		).toEqual([
			['/recent', 'Recently viewed'],
			['/people', 'People'],
			['/sites', 'Sites'],
			['/collections', 'Collections'],
			['/photo-sets', 'Photo Sets'],
			['/tags', 'Tags'],
			['/songs', 'Music'],
			['/loops', 'Loops'],
			['/favorites', 'Favorites'],
			['/organize', 'Organize'],
			['/swap', 'Swaps'],
			['/hidden', 'Hidden'],
			['/insights', 'Insights']
		]);
	});

	it("offers a guest no row whose screen is an admin's", () => {
		const hrefs = open(false).map((row) => row.getAttribute('href'));

		expect(hrefs).not.toContain('/organize');
		expect(hrefs).toContain('/hidden');
	});

	it('ends a row with how many are there, and says nothing for a list it could not read', async () => {
		phoneWidth.yes = true;
		server.totals = { '/people': 1470, '/assets': 12 };
		open(true);
		const count = (href: string) =>
			host!.querySelector(`a[href="${href}"] .count`)?.textContent ?? null;
		await vi.waitFor(() => expect(count('/people')).toBe('1,470'));
		expect(count('/favorites')).toBe('12');
		expect(server.asked).toContainEqual([
			'/assets',
			{ query: { fav: 'yes', limit: 1, offset: 0 } }
		]);
		expect([count('/tags'), count('/organize')]).toEqual([null, null]);

		server.totals = { '/people': 1471, '/assets': 12 };
		libraryChanges.changed();
		await vi.waitFor(() => expect(count('/people')).toBe('1,471'), { timeout: 4000 });
	});

	it('follows the order this account gave its rail', () => {
		phoneWidth.yes = true;
		rail.placeBy('insights', 'people', 'before');
		const hrefs = open(true).map((row) => row.getAttribute('href'));

		expect(hrefs.slice(0, 3)).toEqual(['/recent', '/insights', '/people']);
	});

	const pile = (name: string, band: string, count: number | null) => ({
		name,
		band,
		count,
		pending: true,
		group: null,
		settled: true
	});

	it('says how many are waiting on Organize, once all of them are counted', async () => {
		phoneWidth.yes = true;
		server.queues = [pile('faces', 'decision', null), pile('names', 'decision', 5)];
		open(true);
		const said = () => host!.querySelector('a[href="/organize"] .count')?.textContent ?? null;
		await vi.waitFor(() => expect(heldBoard.found).not.toBeNull());
		flushSync();
		expect(said()).toBeNull();

		server.queues = [
			pile('faces', 'decision', 34),
			pile('names', 'decision', 5),
			pile('copies', 'cleanup', 8)
		];
		libraryChanges.changed();
		await vi.waitFor(() => expect(said()).toBe('39 waiting'), { timeout: 4000 });
	});

	it("asks for no board on a guest's list", () => {
		open(false);

		expect(server.asked.map((one) => (one as unknown[])[0])).not.toContain('/workbench');
	});

	const file = (id: string, more: object = {}) => ({
		id,
		media_type: 'video',
		original_filename: `${id}.mp4`,
		width: 1920,
		height: 1080,
		thumb: true,
		views: 1,
		...more
	});
	const tiles = () => [...host!.querySelectorAll('.strip .tile-frame')];

	it('draws the last files opened under its head, and opens one among them', async () => {
		phoneWidth.yes = true;
		server.viewed = [file('a'), file('b', { width: null, height: null, thumb: false })];
		open(true);
		await vi.waitFor(() => expect(tiles()).toHaveLength(2));

		tiles()[0].querySelector<HTMLElement>('.tile')!.click();
		expect(opened).toHaveBeenCalledWith('a', [
			{ id: 'a', runs: true },
			{ id: 'b', runs: true }
		]);
	});

	it('follows a file opened over it, and drops one that has gone', async () => {
		phoneWidth.yes = true;
		server.viewed = [file('a')];
		open(true);
		await vi.waitFor(() => expect(tiles()).toHaveLength(1));

		server.viewed = [file('b'), file('a'), file('c', { concealed: true })];
		assetState.changed({
			asset_id: 'b',
			favorite: false,
			o_count: 0,
			pinned: false,
			rating: null,
			views: 1
		});
		await vi.waitFor(() => expect(tiles()).toHaveLength(3));

		filesGone.left(['a']);
		await vi.waitFor(() => expect(tiles()).toHaveLength(2));
	});

	it('is titled with its tab', () => {
		open(true);

		expect(host?.querySelector('h1')?.textContent).toContain('Library');
	});
});

describe("Hidden's row on a phone", () => {
	const press = () => host!.querySelector<HTMLButtonElement>('.act button');

	it('opens and shuts Hidden from its end, without leaving the list', () => {
		phoneWidth.yes = true;
		vault.loaded = vault.pinSet = true;
		open(false);
		const row = press()!.closest('li')!;
		expect(row.querySelector('a')?.getAttribute('href')).toBe('/hidden');
		expect(host!.querySelectorAll('.act')).toHaveLength(1);
		expect(row.querySelectorAll('.onward')).toHaveLength(1);
		expect(press()!.closest('a'), 'a press inside a link').toBeNull();

		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => undefined);
		expect(press()!.getAttribute('aria-label')).toBe('Unlock Hidden');
		expect(press()!.getAttribute('aria-pressed')).toBe('false');
		press()!.click();
		expect(ask).toHaveBeenCalledOnce();

		vault.unlocked = true;
		flushSync();
		const lock = vi.spyOn(vault, 'lock').mockResolvedValue(true);
		expect(press()!.getAttribute('aria-label')).toBe('Lock Hidden');
		expect(press()!.getAttribute('aria-pressed')).toBe('true');
		press()!.click();
		expect(lock).toHaveBeenCalledOnce();
	});

	it('has no press until the server has answered, nor on a wide window', () => {
		phoneWidth.yes = true;
		open(true);
		expect(press()).toBeNull();
		phoneWidth.yes = false;
		vault.loaded = true;
		flushSync();
		expect(press()).toBeNull();
	});
});
