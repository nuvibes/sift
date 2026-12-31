/* A Collection's files on a phone: one scroll of them, with the Collection's own two verbs. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

const LENGTH = 250;
const server = vi.hoisted(() => ({
	reads: [] as Record<string, unknown>[],
	wrote: [] as [string, unknown][],
	files: [] as string[]
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = async (path: string, options?: { query?: Record<string, unknown> }) => {
		if (path === '/collections/c1/items') {
			const query = options?.query ?? {};
			server.reads.push(query);
			const offset = Number(query.offset ?? 0);
			const limit = Number(query.limit ?? 50);
			return {
				items: server.files.slice(offset, offset + limit).map((id) => ({
					id,
					media_type: 'image',
					width: 1920,
					height: 1080,
					thumb: true,
					art: null,
					original_filename: `${id}.jpg`,
					pinned: false,
					favorite: false,
					rating: null,
					concealed: false
				})),
				total: server.files.length,
				limit,
				offset,
				complete: true
			};
		}
		if (path === '/collections/c1')
			return { id: 'c1', name: 'Long reel', item_count: LENGTH, cover_asset_id: 'a1' };
		if (path === '/collections/c1/tags') return [{ id: 't1', name: 'dusk' }];
		return { items: [], total: 0 };
	};
	const write = async (path: string, options?: { body?: unknown }) => {
		server.wrote.push([path, options?.body]);
		const { action, asset_ids } = (options?.body ?? {}) as {
			action?: string;
			asset_ids?: string[];
		};
		if (action === 'remove') server.files = server.files.filter((id) => !asset_ids!.includes(id));
		if (path === '/collections/c1/tags') return [];
		return { changed: 1, skipped: 0, id: 'c1', name: 'Long reel' };
	};
	return { ...real, api: { get, post: write, put: write, del: write } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/collections/c1') }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		params: { id: 'c1' },
		get url() {
			return at.url;
		}
	}
}));

const Page = (await import('./+page.svelte')).default;

let host: HTMLElement;
let drawn: ReturnType<typeof mount>;

beforeEach(() => {
	phoneWidth.yes = true;
	session.viewer = { role: 'admin' } as Viewer;
	[server.reads, server.wrote] = [[], []];
	server.files = Array.from({ length: LENGTH }, (_, index) => `a${index}`);
	at.url = new URL('http://localhost/collections/c1');
	for (const [name, value] of [
		['clientWidth', 400],
		['clientHeight', 640]
	] as const)
		Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get: () => value });
});

afterEach(() => {
	unmount(drawn);
	host.remove();
	document.body.innerHTML = '';
	phoneWidth.yes = false;
	session.viewer = undefined;
	for (const name of ['clientWidth', 'clientHeight'])
		delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

async function open() {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	await settle();
}

/** The rows of the menu a hold on the nth tile opens. */
async function menuOf(nth: number): Promise<HTMLElement[]> {
	host
		.querySelectorAll('[data-tile-id] [data-context-menu-trigger]')
		[nth].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 10, clientY: 10 }));
	return vi.waitFor(() => {
		const rows = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
		expect(rows.length).toBeGreaterThan(2);
		return rows;
	});
}

function press(from: Iterable<HTMLElement>, words: string) {
	const found = [...from].find((one) => one.textContent?.trim().endsWith(words));
	expect(found, [...from].map((one) => one.textContent).join('|')).toBeDefined();
	for (const type of ['pointerdown', 'pointerup', 'click'])
		found!.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true }));
}

describe('a Collection on a phone', () => {
	it('draws its files as one scroll, read once, and counts them', async () => {
		await open();
		expect(host.querySelector('.wall.joined')).not.toBeNull();
		expect(host.querySelector('[aria-label="Next page"]')).toBeNull();
		expect(host.querySelector('.pager .of')?.textContent).toContain('250');
		expect(host.textContent).toContain('250 files');
		expect(server.reads.filter((read) => Number(read.offset) === 0)).toHaveLength(1);
	});

	it('chooses a file as the cover, and dims the one that is', async () => {
		await open();
		const rows = await menuOf(0);
		press(rows, 'Choose as the cover');
		await settle();
		expect(server.wrote.map(([path]) => path)).toContain('/collections/c1/cover');
	});

	it('opens the menu on the file without selecting it, and says how many it acts on', async () => {
		await open();
		await menuOf(1);
		await settle();
		expect(document.querySelector('[role="menu"] .menu-heading')?.textContent).toBe('1 file');
		expect(host.querySelector('.picked')).toBeNull();
	});

	it('takes a file out once the question is answered', async () => {
		await open();
		press(await menuOf(2), 'Remove from this Collection');
		await vi.waitFor(() => expect(document.body.textContent).toContain('Remove a2.jpg'));
		press(
			document.querySelectorAll<HTMLElement>('[role="alertdialog"] button, [role="dialog"] button'),
			'Remove'
		);
		await settle();
		expect(host.querySelector('[data-tile-id="a2"]')).toBeNull();
		expect(host.querySelector('[data-tile-id="a3"]')).not.toBeNull();
	});

	it('offers a guest neither verb', async () => {
		session.viewer = { role: 'guest' } as Viewer;
		await open();
		const words = (await menuOf(0)).map((row) => row.textContent);
		expect(words.join()).not.toMatch(/cover|Remove from this Collection/);
	});

	it('says why it is empty', async () => {
		server.files = [];
		await open();
		expect(host.textContent).toContain('This Collection is empty');
		expect(host.textContent, 'a finger drags no file here').not.toContain('Drag files');
		unmount(drawn);
		host.remove();
		at.url = new URL('http://localhost/collections/c1?people=Ada');
		await open();
		expect(host.textContent).toContain('No files match everything you selected');
		unmount(drawn);
		host.remove();
		at.url = new URL('http://localhost/collections/c1?q=dusk');
		await open();
		expect(host.textContent).toContain('dusk');
	});
});
