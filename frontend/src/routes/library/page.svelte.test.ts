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

const server = vi.hoisted(() => ({ totals: {} as Record<string, number>, asked: [] as unknown[] }));

vi.mock('$lib/api/client', async (real) => {
	const actual = await real<typeof import('$lib/api/client')>();
	return {
		...actual,
		api: {
			...actual.api,
			get: async (path: string, options?: unknown) => {
				server.asked.push([path, options]);
				if (!(path in server.totals)) throw new Error('not answering');
				return { items: [], total: server.totals[path] };
			}
		}
	};
});

const { libraryChanges } = await import('$lib/library/changes.svelte');
const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	server.totals = {};
	server.asked = [];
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
	it('leads with Recently viewed, then every kind of thing, each a link to its screen', () => {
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

	it('is titled with its tab', () => {
		open(true);

		expect(host?.querySelector('h1')?.textContent).toContain('Library');
	});
});
