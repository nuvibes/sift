// SPDX-License-Identifier: AGPL-3.0-or-later
/* A press on one of the six walls, or on a Collection's own page, that fails in a toast: a fault in
 * Sift itself is said with its reference, and any other failure in the screen's own words. The
 * answers go through the real client and the real toasts. */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';
import type { Verb } from '$lib/components/common/verbs';
import { ApiError } from '$lib/api/client';
import { songs } from '$lib/entity/songs.svelte';
import { photoSets } from '$lib/library/photo-sets.svelte';
import { collections } from '$lib/library/collections.svelte';
import { people, sites } from '$lib/people/people.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { words } from '$lib/design/testing.svelte';

interface Presses {
	onfavorite: (next: boolean) => unknown;
	onrate: (next: number | null) => unknown;
	ontag: (tag: { id: string }) => unknown;
	onuntag: (id: string) => unknown;
}

const at = vi.hoisted(() => ({
	url: new URL('http://localhost/people'),
	/* What the screen handed the card, the header, the drop, the picker and the bar. */
	presses: null as unknown,
	drop: null as unknown,
	pick: null as unknown,
	verbs: [] as unknown[]
}));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		params: { id: 'one' },
		get url() {
			return at.url;
		}
	}
}));
const held = (_anchor: unknown, props: object) => void (at.presses = props);
vi.mock('$lib/components/entity/EntityCard.svelte', () => ({ default: held }));
vi.mock('$lib/components/entity/EntityHeader.svelte', () => ({ default: held }));
vi.mock('$lib/components/entity/PickPicture.svelte', () => ({
	default: (_anchor: unknown, props: { onpick: unknown }) => void (at.pick = props.onpick)
}));
vi.mock('$lib/components/common/drag-assign.svelte', async (importActual) => {
	const actual = await importActual<typeof import('$lib/components/common/drag-assign.svelte')>();
	return {
		...actual,
		dropTarget: (given: Parameters<typeof actual.dropTarget>[0]) => {
			if (given.onassign) at.drop = given.onassign;
			return actual.dropTarget(given);
		}
	};
});
vi.mock('$lib/components/common/verbs', async (importActual) => {
	const actual = await importActual<typeof import('$lib/components/common/verbs')>();
	return {
		...actual,
		barShape: (verbs: Verb[]) => {
			at.verbs = verbs;
			return actual.barShape(verbs);
		}
	};
});

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;

interface Press {
	what: string;
	own: string;
	press: () => unknown;
}

const presses = () => at.presses as Presses;
const heart: Press = {
	what: 'a favorite',
	own: "Sift couldn't save your favorite",
	press: () => presses().onfavorite(true)
};
const stars: Press = {
	what: 'a rating',
	own: "Sift couldn't save your rating",
	press: () => presses().onrate(4)
};
/* The store answers a refused write as files left out, and throws where the press itself broke. */
const dropped = (own: string, breaks: (why: Error) => void): Press => ({
	what: 'files dropped on it',
	own,
	press: () => {
		breaks(
			status === 500
				? new ApiError(500, SAID, SAID, undefined, false, false, undefined, REFERENCE)
				: new ApiError(status, 'Busy.')
		);
		return (at.drop as (ids: string[], id: string) => unknown)(['a1'], 'one');
	}
});
const ADDED = "Sift couldn't add those files";

interface Screen {
	what: string;
	path: string;
	load: () => Promise<{ default: unknown }>;
	presses: Press[];
}

const SCREENS: Screen[] = [
	{
		what: 'People',
		path: '/people',
		load: () => import('./people/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped(ADDED, (why) => vi.spyOn(people, 'assign').mockRejectedValueOnce(why))
		]
	},
	{
		what: 'Sites',
		path: '/sites',
		load: () => import('./sites/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped("Sift couldn't file those files under that Site", (why) =>
				vi.spyOn(people, 'filedUnder').mockRejectedValueOnce(why)
			)
		]
	},
	{
		what: 'Tags',
		path: '/tags',
		load: () => import('./tags/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped("Sift couldn't tag those files", (why) =>
				vi.spyOn(tags, 'assign').mockRejectedValueOnce(why)
			)
		]
	},
	{
		what: 'Collections',
		path: '/collections',
		load: () => import('./collections/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped(ADDED, (why) => vi.spyOn(collections, 'add').mockRejectedValueOnce(why))
		]
	},
	{
		what: 'Photo Sets',
		path: '/photo-sets',
		load: () => import('./photo-sets/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped(ADDED, (why) => vi.spyOn(photoSets, 'add').mockRejectedValueOnce(why))
		]
	},
	{
		what: 'Music',
		path: '/songs',
		load: () => import('./songs/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped(ADDED, (why) => vi.spyOn(songs, 'add').mockRejectedValueOnce(why))
		]
	},
	{
		what: "a Collection's own page",
		path: '/collections/one',
		load: () => import('./collections/[id]/+page.svelte'),
		presses: [
			heart,
			stars,
			dropped(ADDED, (why) => vi.spyOn(collections, 'add').mockRejectedValueOnce(why)),
			{
				what: 'a tag put on',
				own: "Sift couldn't add that Tag",
				press: () => presses().ontag({ id: 't1' })
			},
			{
				what: 'a tag taken off',
				own: "Sift couldn't remove that Tag",
				press: () => presses().onuntag('t1')
			},
			{
				what: 'its cover',
				own: "Sift couldn't use that picture as the cover",
				press: () => (at.pick as (id: string) => unknown)('a1')
			},
			{
				what: 'a file taken out',
				own: "Sift couldn't remove that file from this Collection",
				press: async () => {
					await vi.waitFor(() => {
						const verbs = at.verbs as Verb[];
						void verbs.find((one) => one.id === 'remove-from-collection')?.run?.(['a1']);
						flushSync();
						const yes = document.querySelector<HTMLButtonElement>('button.confirm');
						expect(yes).not.toBeNull();
						yes!.click();
					});
				}
			}
		]
	}
];

/* Which requests fail, and how. */
let fails: (method: string, asked: URL) => boolean;
let status: number;
let drawn: ReturnType<typeof mount> | undefined;

const ROW = {
	id: 'one',
	name: 'Harbor',
	counts: {},
	asset_count: 0,
	item_count: 1,
	favorite: false
};
const FILE = { id: 'a1', media_type: 'image', width: 10, height: 10, original_filename: 'a.jpg' };

/* The first page loads most of the client. */
beforeAll(async () => {
	for (const { load } of SCREENS) await load();
}, 60_000);

beforeEach(() => {
	for (const store of [people, sites, tags, collections]) store.forget();
	fails = (method) => method !== 'GET';
	vi.stubGlobal(
		'fetch',
		vi.fn(async (asked: URL | string, init?: RequestInit) => {
			const url = new URL(String(asked), 'http://localhost');
			const failed = fails(init?.method ?? 'GET', url);
			const wall = /^\/api\/(people|sites|tags|collections|photo-sets|songs)$/.test(url.pathname);
			const found = wall && !url.searchParams.get('prefix') ? [ROW] : [];
			const items = url.pathname === '/api/collections/one/items' ? [FILE] : found;
			const body = failed
				? { detail: 'Something went wrong in Sift.' }
				: url.pathname === '/api/collections/one'
					? ROW
					: url.pathname.endsWith('/one/tags')
						? []
						: { items, total: items.length, offset: 0 };
			return new Response(JSON.stringify(body), {
				status: failed ? status : 200,
				headers: { 'content-type': 'application/json', 'x-correlation-id': REFERENCE }
			});
		})
	);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	session.viewer = undefined;
	[at.presses, at.drop, at.pick, at.verbs] = [null, null, null, []];
	toasts.clear();
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

async function open(screen: Screen, search = ''): Promise<void> {
	session.viewer = { id: 'u1', username: 'wren', role: 'admin' } as Viewer;
	at.url = new URL(`http://localhost${screen.path}${search}`);
	drawn = mount((await screen.load()).default as Component, { target: document.body });
}

/** The one toast a press that failed leaves. */
async function saidOf(press: () => unknown, answered: number) {
	status = answered;
	await press();
	return vi.waitFor(() => {
		flushSync();
		expect(toasts.items).toHaveLength(1);
		return toasts.items[0];
	});
}

const EVERY = SCREENS.flatMap((screen) =>
	screen.presses.map((one) => ({ ...one, screen, where: screen.what }))
);

describe.each(EVERY)('$where: $what', ({ screen, press, own }) => {
	beforeEach(async () => {
		await open(screen);
		await vi.waitFor(() => {
			flushSync();
			expect(at.presses).toMatchObject({ name: 'Harbor' });
			expect(at.drop).not.toBeNull();
			if (screen.path === '/collections/one') expect(at.verbs).not.toEqual([]);
		});
	});

	it('gives the reference of a fault in Sift', async () => {
		const toast = await saidOf(press, 500);
		expect(toast).toMatchObject({ message: SAID, reference: REFERENCE, tone: 'error' });
	});

	it('keeps its own words for any other failure', async () => {
		const toast = await saidOf(press, 503);
		expect(toast).toMatchObject({ message: own, tone: 'error' });
		expect(toast.reference).toBeUndefined();
	});
});

describe('files dropped on it that Sift could not reach', () => {
	const store: Record<string, () => { mockResolvedValueOnce: (value: never) => unknown }> = {
		People: () => vi.spyOn(people, 'assign'),
		Sites: () => vi.spyOn(people, 'filedUnder'),
		Tags: () => vi.spyOn(tags, 'assign'),
		Collections: () => vi.spyOn(collections, 'add'),
		'Photo Sets': () => vi.spyOn(photoSets, 'add'),
		Music: () => vi.spyOn(songs, 'add'),
		"a Collection's own page": () => vi.spyOn(collections, 'add')
	};

	it.each(SCREENS)('$what: says so, and never that they were there already', async (screen) => {
		await open(screen);
		await vi.waitFor(() => {
			flushSync();
			expect(at.drop).not.toBeNull();
		});
		store[screen.what]().mockResolvedValueOnce({ changed: 0, skipped: 2 } as never);
		await (at.drop as (ids: string[], id: string) => unknown)(['a1', 'a2'], 'one');
		const noun = screen.what === 'Photo Sets' ? 'pictures' : 'files';
		expect(toasts.items.map((one) => one.message)).toEqual([`2 ${noun} couldn't be included`]);
	});
});

describe('People: a typed search', () => {
	const [wall] = SCREENS;
	const search = () => open(wall, '?q=Harbour');

	it.each([
		[500, SAID, REFERENCE],
		[503, "Sift couldn't run that search", undefined]
	])('that is answered %i says so', async (answered, said, reference) => {
		fails = (_method, asked) => Boolean(asked.searchParams.get('prefix'));
		const toast = await saidOf(search, answered);
		expect(toast.message).toBe(said);
		expect(toast.reference).toBe(reference);
	});

	it.each([
		[500, SAID, REFERENCE],
		[503, "Sift couldn't add that name", undefined],
		[409, 'Harbor already has that name', undefined]
	])('whose words could not be kept as a name, answered %i', async (answered, said, reference) => {
		await search();
		const press = async (label: string) =>
			vi.waitFor(() => {
				flushSync();
				const button = [...document.querySelectorAll('button')].find((one) => words(one) === label);
				expect(button).toBeDefined();
				button!.click();
			});
		await press('Harbor');
		const toast = await saidOf(() => press('Yes, add the name'), answered);
		expect(toast.message).toBe(said);
		expect(toast.reference).toBe(reference);
	});
});
