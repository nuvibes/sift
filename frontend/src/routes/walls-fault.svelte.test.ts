// SPDX-License-Identifier: AGPL-3.0-or-later
/* The six walls and a Collection's own page, when what they read fails: a fault in Sift itself is
 * said with the reference its log line has, and any other failure in the screen's own sentence.
 * The answers go through the real client, so the reference comes from the header a 500 carries. */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';
import { collections } from '$lib/library/collections.svelte';
import { people, sites } from '$lib/people/people.svelte';
import { tags } from '$lib/entity/tags.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { words } from '$lib/design/testing.svelte';

const at = vi.hoisted(() => ({ url: new URL('http://localhost/people'), id: '' }));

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
		get params() {
			return { id: at.id };
		},
		get url() {
			return at.url;
		}
	}
}));

const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;

interface Screen {
	what: string;
	path: string;
	/** The read that fails, under `/api`. */
	read: string;
	own: string;
	load: () => Promise<{ default: unknown }>;
}

const collection = () => import('./collections/[id]/+page.svelte');
const THIS_COLLECTION = "This Collection couldn't be loaded.";

const SCREENS: Screen[] = [
	{
		what: 'People',
		path: '/people',
		read: '/people',
		own: "The people couldn't be loaded.",
		load: () => import('./people/+page.svelte')
	},
	{
		what: 'Sites',
		path: '/sites',
		read: '/sites',
		own: "The Sites couldn't be loaded.",
		load: () => import('./sites/+page.svelte')
	},
	{
		what: 'Tags',
		path: '/tags',
		read: '/tags',
		own: "The tags couldn't be loaded.",
		load: () => import('./tags/+page.svelte')
	},
	{
		what: 'Collections',
		path: '/collections',
		read: '/collections',
		own: "The Collections couldn't be loaded.",
		load: () => import('./collections/+page.svelte')
	},
	{
		what: 'Photo Sets',
		path: '/photo-sets',
		read: '/photo-sets',
		own: "The Photo Sets couldn't be loaded.",
		load: () => import('./photo-sets/+page.svelte')
	},
	{
		what: 'Music',
		path: '/songs',
		read: '/songs',
		own: "The songs couldn't be loaded.",
		load: () => import('./songs/+page.svelte')
	},
	{
		what: 'a Collection, its own row unread',
		path: '/collections/one',
		read: '/collections/one',
		own: THIS_COLLECTION,
		load: collection
	},
	{
		what: 'a Collection, its files unread',
		path: '/collections/one',
		read: '/collections/one/items',
		own: THIS_COLLECTION,
		load: collection
	}
];

let failing: { read: string; status: number };
let drawn: ReturnType<typeof mount> | undefined;

/* The first page loads most of the client. */
beforeAll(async () => {
	for (const { load } of SCREENS) await load();
}, 60_000);

beforeEach(() => {
	for (const held of [people, sites, tags, collections]) held.forget();
	vi.stubGlobal(
		'fetch',
		vi.fn(async (asked: URL | string) => {
			const { pathname } = new URL(String(asked), 'http://localhost');
			const fails = pathname === `/api${failing.read}`;
			const row = pathname === '/api/collections/one';
			const bare = pathname.endsWith('/one/tags');
			return new Response(
				JSON.stringify(
					fails
						? { detail: 'Something went wrong in Sift.' }
						: row
							? { id: 'one', name: 'Harbor', item_count: 0 }
							: bare
								? []
								: { items: [], total: 0, offset: 0 }
				),
				{
					status: fails ? failing.status : 200,
					headers: { 'content-type': 'application/json', 'x-correlation-id': REFERENCE }
				}
			);
		})
	);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.unstubAllGlobals();
});

/** The problem line of a screen whose read is answered with this status. */
async function lineOf(screen: Screen, status: number, role: Viewer['role']) {
	failing = { read: screen.read, status };
	session.viewer = { id: 'u1', username: 'wren', role } as Viewer;
	at.url = new URL(`http://localhost${screen.path}`);
	at.id = 'one';
	drawn = mount((await screen.load()).default as Component, { target: document.body });
	return vi.waitFor(() => {
		flushSync();
		const lines = [...document.querySelectorAll('p.problem')];
		expect(lines).toHaveLength(1);
		return lines[0];
	});
}

describe.each(SCREENS)('$what', (screen) => {
	it('gives an admin the reference of a fault in Sift, and its line in the log', async () => {
		const line = await lineOf(screen, 500, 'admin');
		expect(words(line)).toBe(`${SAID} Open the log`);
		expect(line.querySelector('a')?.getAttribute('href')).toContain(`find=${REFERENCE}`);
	});

	it('gives a guest the reference alone', async () => {
		const line = await lineOf(screen, 500, 'guest');
		expect(words(line)).toBe(SAID);
		expect(line.querySelector('a')).toBeNull();
	});

	it('keeps its own sentence for any other failure', async () => {
		const line = await lineOf(screen, 503, 'admin');
		expect(words(line)).toBe(screen.own);
		expect(line.querySelector('a')).toBeNull();
	});
});
