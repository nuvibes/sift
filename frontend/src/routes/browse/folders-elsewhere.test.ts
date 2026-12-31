/* Browse left open while the library's folders change in another tab: its empty wall says how they
 * stand now, and a wall with files in it asks nothing more. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { asTheFeed, libraryChanges } from '$lib/library/changes.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

const SHELF = { id: 'r1', name: 'Shelf', abs_path: 'D:/Shelf', reachable: true };
const server = vi.hoisted(() => ({
	roots: [] as object[],
	files: [] as object[],
	asked: [] as string[]
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = async (path: string) => {
		server.asked.push(path);
		if (path === '/library/folders') return { folders: [] };
		if (path === '/library/roots') return { roots: server.roots };
		if (path === '/assets')
			return {
				items: server.files,
				total: server.files.length,
				limit: 24,
				offset: 0,
				complete: true,
				problems: []
			};
		if (path === '/settings') return { sections: [] };
		throw new real.ApiError(404, 'not here');
	};
	const write = async () => ({});
	return { ...real, api: { get, post: write, put: write, del: write } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { state: {}, params: {}, url: new URL('http://localhost/browse') }
}));

const Browse = (await import('./+page.svelte')).default;

const NO_FOLDERS = "You haven't added any folders yet.";
const NOT_SCANNED = "Sift hasn't scanned your folders yet.";

let host: HTMLElement;
let drawn: ReturnType<typeof mount>;

beforeEach(() => {
	session.viewer = { id: 'u1', role: 'admin' } as Viewer;
	server.roots = [];
	server.files = [];
	server.asked = [];
});

afterEach(() => {
	unmount(drawn);
	host.remove();
	session.viewer = undefined;
});

async function answered() {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

async function open() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Browse, { target: host });
	await answered();
}

async function bell() {
	asTheFeed(() => libraryChanges.changed());
	await answered();
}

const rootsAsked = () => server.asked.filter((path) => path === '/library/roots').length;

it('hears of the first folder, added in another tab', async () => {
	await open();
	expect(host.textContent).toContain(NO_FOLDERS);

	server.roots = [SHELF];
	await bell();
	expect(host.textContent).not.toContain(NO_FOLDERS);
	expect(host.textContent).toContain(NOT_SCANNED);
});

it('asks nothing of the folders while the wall has files, and again once it is emptied', async () => {
	server.roots = [SHELF];
	server.files = [{ id: 'a1', media_type: 'video', duration_ms: 4000, favorite: false, rating: 0 }];
	await open();
	const once = rootsAsked();
	await bell();
	expect(rootsAsked()).toBe(once);

	server.roots = [];
	server.files = [];
	libraryChanges.changed();
	await vi.waitFor(async () => {
		await answered();
		expect(host.textContent).toContain(NO_FOLDERS);
	});
});
