/*
 * "Select all 312,027": what the bar offers, what it says while the server lists them, and what
 * each verb sends in place of ids. The server is stood in for; the grid, the bar, the menus and the
 * sheets are the real ones.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { LOOP_SOURCE } from '$lib/grid/grid.svelte';
import { movable } from '$lib/library/movable.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { SvelteURL } from 'svelte/reactivity';

const LIBRARY = 312_027;

const server = vi.hoisted(() => ({
	/** A selection of its own a test: a task of the last one is still followed as the next begins. */
	made: 0,
	id: 'sel',
	/** What the selection answers next. */
	state: 'ready' as 'listing' | 'ready' | 'failed',
	files: 312_027,
	hidden: null as number | null,
	task: null as Record<string, unknown> | null,
	refuse: null as Error | null,
	posts: [] as { path: string; query?: Record<string, unknown>; body?: Record<string, unknown> }[],
	dropped: [] as string[],
	reads: 0
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse?q=fen') as URL }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets' || path === '/loops') {
				server.reads += 1;
				const offset = Number(options?.query?.offset ?? 0);
				const limit = Number(options?.query?.limit ?? 50);
				return {
					items: Array.from({ length: limit }, (_, each) => ({
						id: `a${offset + each}`,
						media_type: 'video',
						width: 1920,
						height: 1080,
						duration_ms: 4000,
						thumb: true,
						favorite: false,
						rating: 0,
						concealed: false,
						shared: false,
						original_filename: `a${offset + each}.mp4`
					})),
					total: LIBRARY,
					total_bytes: 5_000_000_000,
					limit,
					offset,
					complete: true
				};
			}
			if (path.startsWith('/selections/'))
				return {
					id: path.slice('/selections/'.length),
					files: server.files,
					state: server.state,
					task: server.task
				};
			if (path === '/library/roots') return { roots: [{ id: 'r', name: 'Fen' }] };
			if (path === '/library/folders')
				return {
					folders: [
						{
							id: 'd-reeds',
							root_id: 'r',
							parent_id: null,
							name: 'Reeds',
							rel_path: 'Reeds',
							writable: true
						}
					]
				};
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			if (path === '/tags') return { items: [{ id: 't1', name: 'dunes' }], total: 1 };
			return { items: [], total: 0, groups: [], boxes: [], clauses: [], terms: {}, problems: [] };
		}),
		post: vi.fn(
			async (
				path: string,
				options?: { query?: Record<string, unknown>; body?: Record<string, unknown> }
			) => {
				if (path === '/selections') {
					server.posts.push({ path, query: options?.query });
					const { id, files, hidden, state } = server;
					return { id, files, hidden, state, task: null };
				}
				if (path === '/assets/delete/check') {
					server.posts.push({ path, body: options?.body });
					return { inside_archives: 0, unwritable: 0, extra_copies: 0, why: null };
				}
				if (options?.body?.selection || options?.body?.asset_ids) {
					server.posts.push({ path, body: options.body });
					if (server.refuse) throw server.refuse;
					return { changed: 0, skipped: 0, reason: null, job_id: 'job' };
				}
				return {};
			}
		),
		put: vi.fn(async () => ({})),
		del: vi.fn(async (path: string) => {
			if (path.endsWith(`/${server.id}`)) server.dropped.push(path);
		})
	}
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

vi.setConfig({ testTimeout: 30_000 });

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	server.id = `sel${(server.made += 1)}`;
	Object.assign(server, {
		state: 'ready',
		files: LIBRARY,
		task: null,
		refuse: null,
		posts: [],
		dropped: [],
		reads: 0
	});
	at.url = new SvelteURL('http://localhost/browse?q=fen');
	session.viewer = { role: 'admin', can_save_to_device: true } as Viewer;
	movable.forget();
	toasts.clear();
	// jsdom gives every box no size, and a wall of no width draws no tile.
	vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200);
	vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(900);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	toasts.clear();
	vi.restoreAllMocks();
});

const words = (node: Element | null) =>
	(node?.textContent ?? '')
		.replace(/[\uE000-\uF8FF]/g, '')
		.replace(/\s+/g, ' ')
		.trim();
const bar = () => words(host.querySelector('.bar'));
const tiles = () => [...host.querySelectorAll<HTMLElement>('.placed')];
const ringed = () => tiles().filter((tile) => tile.querySelector('.ring')).length;

const click = (tile: HTMLElement, keys: MouseEventInit = { ctrlKey: true }) => {
	tile.dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ...keys })
	);
	flushSync();
};

function press(starts: string): HTMLButtonElement {
	const found = [...host.querySelectorAll<HTMLButtonElement>('.bar button')].find((one) =>
		words(one).startsWith(starts)
	);
	if (!found) throw new Error(`no "${starts}" on the bar: ${bar()}`);
	return found;
}

const until = <T>(look: () => T) =>
	vi.waitFor(
		() => {
			flushSync();
			return look();
		},
		{ timeout: 8000 }
	);

async function wall(extra: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here', ...extra }
	});
	await until(() => expect(tiles().length).toBeGreaterThan(3));
	click(tiles()[0]);
	await until(() => expect(bar()).toContain('1 file selected'));
}

async function everything(extra: Record<string, unknown> = {}) {
	await wall(extra);
	press('Select all').click();
	await until(() => expect(bar()).toContain('files selected'));
}

const sent = (path: string) => server.posts.filter((one) => one.path === path);

/** A row of the menu a press on the bar opens. */
async function row(door: string, name: string): Promise<HTMLElement> {
	const opener = host.querySelector<HTMLElement>(`.bar button[aria-label^="${door}"]`);
	(opener ?? press(door)).dispatchEvent(
		new PointerEvent('pointerdown', { bubbles: true, button: 0 })
	);
	return until(() => {
		const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
			words(one).startsWith(name)
		);
		if (!found) throw new Error(`no ${name} row`);
		return found;
	});
}

it('offers every file the filters match beside Select 1,000, by the true count', async () => {
	await wall();
	expect(bar()).toContain('Select 1,000 of 312,027');
	expect(bar()).toContain('Select all 312,027');

	press('Select all').click();
	await until(() => expect(bar()).toContain('312,027 files selected'));
	const [made] = sent('/selections');
	expect(made.query).toMatchObject({ q: 'fen', wall: expect.stringMatching(/ \/browse$/) });
	expect(bar()).not.toContain('Select ');
	expect(ringed()).toBe(tiles().length);
});

it('says the count the server answered, which is what this User may see', async () => {
	session.viewer = { role: 'guest', can_save_to_device: false } as Viewer;
	server.files = 4_200;
	await everything();
	expect(bar()).toContain('4,200 files selected');
});

it('keeps Select 1,000 a pick by id, and asks the server to keep nothing', async () => {
	await wall();
	press('Select 1,000').click();
	await until(() => expect(bar()).toContain('1,000 files selected'));
	expect(sent('/selections')).toEqual([]);
});

it('is not offered on a wall of Loops, whose rows are not files', async () => {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Loops', empty: 'Nothing here', source: LOOP_SOURCE }
	});
	await until(() => expect(tiles().length).toBeGreaterThan(3));
	click(tiles()[0]);
	expect(bar()).toContain('Select 1,000');
	expect(bar()).not.toContain('Select all');
});

it('says it is listing, and the verbs wait until it has', async () => {
	server.state = 'listing';
	await wall();
	press('Select all').click();
	await until(() => expect(bar()).toContain('Listing 312,027 files'));
	expect(press('Remove').disabled).toBe(true);
	expect(press('Add to').disabled).toBe(true);

	server.state = 'ready';
	server.files = 312_020;
	await until(() => expect(bar()).toContain('312,020 files selected'));
	expect(press('Remove').disabled).toBe(false);
});

it('lets go, and says so, where the files could not be listed', async () => {
	server.state = 'listing';
	await wall();
	press('Select all').click();
	await until(() => expect(bar()).toContain('Listing'));
	server.state = 'failed';
	await until(() => expect(host.querySelector('.bar')).toBeNull());
	expect(toasts.items.at(-1)?.message).toContain("Sift couldn't list the files");
});

it('leaves out what is unticked, and sends it so', async () => {
	await everything();
	click(tiles()[1], {});
	click(tiles()[2], {});
	expect(bar()).toContain('312,025 files selected');
	expect(ringed()).toBe(tiles().length - 2);

	(await row('Add to', 'Favorites')).click();
	await until(() => expect(sent('/assets/favorite')).toHaveLength(1));
	expect(sent('/assets/favorite')[0].body).toEqual({
		selection: { id: server.id, except_ids: ['a1', 'a2'] },
		favorite: true
	});
	// The act has it: nothing is selected, and the list stays until its task is done with it.
	await until(() => expect(host.querySelector('.bar')).toBeNull());
	expect(server.dropped).toEqual([]);
});

it('follows the task to its end, reads the wall again, then lets the server delete the list', async () => {
	await everything();
	(await row('Add to', 'Favorites')).click();
	server.task = {
		job_id: 'job',
		title: 'Save the ratings of 312,027 files',
		state: 'running',
		progress: 0.5,
		note: '156,000 of 312,027 files'
	};
	await until(() =>
		expect(toasts.items.at(-1)?.message).toBe(
			'Save the ratings of 312,027 files \u2014 156,000 of 312,027 files'
		)
	);
	const reads = server.reads;
	server.task = { ...server.task, state: 'done', note: 'Saved the ratings of 312,027 files.' };
	await until(() =>
		expect(toasts.items.at(-1)?.message).toBe('Saved the ratings of 312,027 files')
	);
	expect(server.dropped).toEqual([`/selections/${server.id}`]);
	await until(() => expect(server.reads).toBeGreaterThan(reads));
});

it('asks before a delete by the whole count, and checks and sends the selection', async () => {
	await everything();
	press('Remove').click();
	await until(() => expect(words(document.body)).toContain('Remove 312,027 files from Sift?'));
	await until(() => expect(sent('/assets/delete/check')).toHaveLength(1));
	const selection = { id: server.id, except_ids: [] };
	expect(sent('/assets/delete/check')[0].body).toEqual({ selection });
	const yes = [...document.querySelectorAll<HTMLButtonElement>('button')].filter(
		(one) => words(one) === 'Remove from Sift'
	);
	yes.at(-1)!.click();
	await until(() => expect(sent('/assets/delete')).toHaveLength(1));
	expect(sent('/assets/delete')[0].body).toEqual({ selection, mode: 'sift' });
});

it('says a refusal in the server\u2019s words and keeps the selection it still has', async () => {
	const { ApiError } = await import('$lib/api/client');
	const busy = 'Sift is still working on that selection: "Add the tag dunes to 312,027 files".';
	server.refuse = new ApiError(409, busy, busy, undefined, false, true);
	await everything();
	(await row('Add to', 'Favorites')).click();
	await until(() => expect(toasts.items.at(-1)?.message).toContain('still working on that'));
	expect(bar()).toContain('312,027 files selected');
});

it.each([
	['none in Hidden', 0, ['Hide'], 'Hide', true],
	['all in Hidden', LIBRARY, ['Unhide'], 'Unhide', false],
	['some in Hidden, taken out', 12, ['Hide', 'Unhide'], 'Unhide', false],
	['some in Hidden, the rest put in', 12, ['Hide', 'Unhide'], 'Hide', true],
	['Hidden locked', null, ['Hide'], 'Hide', true]
])('with %s offers the way that changes something', async (_name, hidden, ways, press, vault) => {
	server.hidden = hidden;
	await everything();
	const one = await row('More for', press);
	const rows = [...document.querySelectorAll('[role="menuitem"]')].map(words);
	expect(rows.filter((each) => each === 'Hide' || each === 'Unhide')).toEqual(ways);
	one.click();
	await until(() => expect(sent('/assets/vault')).toHaveLength(1));
	expect(sent('/assets/vault')[0].body).toMatchObject({ vault });
});

it('greys a verb that takes fewer, with how many it takes', async () => {
	await everything();
	const share = await row('More for', 'Share');
	expect(share.getAttribute('aria-disabled') ?? share.getAttribute('data-disabled')).not.toBeNull();
	expect(words(share)).toContain('Select 1,000 files or fewer to share them.');
	const rows = [...document.querySelectorAll('[role="menuitem"]')].map(words);
	expect(rows.find((one) => one.startsWith('Compress'))).toContain(
		'Select 1,000 files or fewer to compress them.'
	);
	share.click();
	expect(server.posts.map((one) => one.path)).toEqual(['/selections']);
});

it.each([
	['Escape', () => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))],
	['another question', () => at.url.searchParams.set('q', 'reeds')],
	['the cross', () => host.querySelector<HTMLElement>('.bar .clear')!.click()]
])('drops it, and has the server drop it, on %s', async (_name, act) => {
	await everything();
	act();
	await until(() => expect(host.querySelector('.bar')).toBeNull());
	expect(server.dropped).toEqual([`/selections/${server.id}`]);
});

it('keeps it through another order, which matches the same files', async () => {
	await everything();
	at.url.searchParams.set('sort', 'oldest');
	await until(() => expect(server.reads).toBeGreaterThan(1));
	expect(bar()).toContain('312,027 files selected');
	expect(server.dropped).toEqual([]);
});

it('drops it as its wall goes', async () => {
	await everything();
	void unmount(mounted!);
	mounted = null;
	expect(server.dropped).toEqual([`/selections/${server.id}`]);
});
