import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import AssetGrid from './AssetGrid.svelte';
import { LOOP_SOURCE } from '$lib/grid/grid.svelte';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';

const asked = vi.hoisted(() => ({
	queries: [] as Record<string, unknown>[],
	paths: [] as string[]
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/people/1') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets' || path === '/loops') {
				asked.paths.push(path);
				asked.queries.push(options?.query ?? {});
				return { items: [], total: 0, limit: 50, offset: 0, complete: true };
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async () => undefined),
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

afterEach(() => {
	host?.remove();
	asked.queries = [];
	asked.paths = [];
	at.url = new URL('http://localhost/people/1');
});

async function grid(query: Record<string, string>) {
	host = document.createElement('div');
	document.body.append(host);
	mount(AssetGrid, {
		target: host,
		props: { query, title: 'Files', empty: 'Nothing here' }
	});
	flushSync();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
	return asked.queries.at(-1) ?? {};
}

describe('a screen that carries its own constraint', () => {
	it('asks for the filters in the address as well as its own constraint', async () => {
		at.url = new URL('http://localhost/people/1?q=tags%3Abeach');

		const sent = await grid({ people: 'Jane Doe' });

		expect(sent.people, 'the screen stopped being about this person').toBe('Jane Doe');
		expect(sent.q, 'the filter on the bar never reached the server').toBe('tags:beach');
	});

	it('asks for BOTH people where the address names one as well', async () => {
		at.url = new URL('http://localhost/people/1?people=Jane+Else');

		const sent = await grid({ people: 'Jane Doe' });

		expect(sent.people).toEqual(['Jane Doe', 'Jane Else']);
	});

	it('cannot be pointed at somebody else by the address', async () => {
		at.url = new URL('http://localhost/people/1?people=Jane+Else');

		const sent = await grid({ people: 'Jane Doe' });

		expect(sent.people).toContain('Jane Doe');
	});

	it('keeps an exclusion and a choice whole rather than gluing them to its own value', async () => {
		at.url = new URL('http://localhost/people/1?people=-Jane+Else');

		const sent = await grid({ people: 'Jane Doe' });

		expect(sent.people).toEqual(['Jane Doe', '-Jane Else']);
	});

	it('does not ask twice for a value the screen and the address both carry', async () => {
		at.url = new URL('http://localhost/browse?tags=beach');

		const sent = await grid({ tags: 'beach' });

		expect(sent.tags).toBe('beach');
	});

	it('draws every value of a name the address gives more than once', async () => {
		at.url = new URL('http://localhost/browse?tags=beach&tags=sunset');

		const sent = await grid({});

		expect(sent.tags).toEqual(['beach', 'sunset']);
	});

	it('still lets the screen win a field a file has only one of', async () => {
		at.url = new URL('http://localhost/favorites?fav=no');

		const sent = await grid({ fav: 'yes' });

		expect(sent.fav).toBe('yes');
	});

	it('takes only the query language out of the address, never the rest of it', async () => {
		at.url = new URL('http://localhost/people/1?sort=oldest&offset=120&nonsense=x');

		const sent = await grid({ people: 'Jane Doe' });

		expect(sent.offset, 'the address decided which page this is').toBe(0);
		expect(sent.nonsense).toBeUndefined();
		expect(sent.sort).toBe('oldest');
	});

	it('orders a wall of files similar to one file by Similarity unless one was picked', async () => {
		at.url = new URL('http://localhost/browse?like=01HX0000000000000000000007');

		const sent = await grid({ like: '01HX0000000000000000000007' });

		expect(sent.sort).toBe('similarity');
		const sorts = screenBar.tools.sorts;
		const offered = typeof sorts === 'string' ? [] : (sorts?.map((option) => option.value) ?? []);
		expect(offered).toContain('similarity');
		expect(offered).not.toContain('relevance');
	});

	it('still works for a screen whose query IS the address', async () => {
		at.url = new URL('http://localhost/browse?q=tags%3Abeach');

		const sent = await grid({ q: 'tags:beach' });

		expect(sent.q).toBe('tags:beach');
	});

	it('tells the bar nothing of its own there, so a pick is one question and not two', async () => {
		at.url = new URL('http://localhost/browse?tags=beach&media=image');

		const sent = await grid({ tags: 'beach', media: 'image' });

		expect(screenBar.tools.query).toEqual({});
		expect(sent.own, 'a filter somebody chose was called the page itself').toBeUndefined();
	});
});

it('stops the page on its way when somebody leaves the screen', async () => {
	let sent: AbortSignal | undefined;
	vi.mocked(api.get).mockImplementationOnce(((_path: string, options: { signal: AbortSignal }) => {
		sent = options.signal;
		return new Promise(() => {});
	}) as never);
	host = document.createElement('div');
	document.body.append(host);
	const wall = mount(AssetGrid, { target: host, props: { query: {}, title: 'Files', empty: '' } });
	flushSync();
	expect(sent?.aborted).toBe(false);

	await unmount(wall);

	expect(sent?.aborted).toBe(true);
});

describe("a wall of marks takes the bar's filters", () => {
	async function marks(query: Record<string, string>, filesQuery?: Record<string, string>) {
		host = document.createElement('div');
		document.body.append(host);
		mount(AssetGrid, {
			target: host,
			props: { query, filesQuery, source: LOOP_SOURCE, title: 'Loops', empty: 'None' }
		});
		flushSync();
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
		return asked.queries.at(-1) ?? {};
	}

	it("asks the marks' route with the address's filters and the page's own narrowing", async () => {
		at.url = new URL('http://localhost/people/1?show=loops&tags=beach');

		const sent = await marks({ person: 'p1' }, { people: 'Jane Doe' });

		expect(asked.paths.at(-1)).toBe('/loops');
		expect(sent.person, 'the tab stopped being about this person').toBe('p1');
		expect(sent.tags, 'the chip on the bar never reached the wall').toBe('beach');
	});

	it('tells the bar the wall in the words it counts in, and offers it the panel', async () => {
		at.url = new URL('http://localhost/people/1?show=loops');

		await marks({ person: 'p1' }, { people: 'Jane Doe' });

		expect(screenBar.tools.filterable).toBe(true);
		expect(screenBar.tools.query).toEqual({ loops: 'any', people: 'Jane Doe' });
	});

	it('counts the files that have a mark on the plain Loops wall', async () => {
		at.url = new URL('http://localhost/loops');

		await marks({});

		expect(screenBar.tools.query).toEqual({ loops: 'any' });
	});

	it('tells the bar the Loops column is one row here, so the panel leaves it out', async () => {
		at.url = new URL('http://localhost/loops');

		await marks({});

		expect(screenBar.tools.fixed).toEqual(['loops']);
	});
});
