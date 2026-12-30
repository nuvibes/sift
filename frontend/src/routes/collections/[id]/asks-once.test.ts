// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * An answer of nothing is asked for once. The pager leaves with it, the body grows, and a page
 * holds more rows: asked again for them, the pager would come back, and so on without end.
 *
 * jsdom lays nothing out, so the body's height is worked out here as the frame does, with and
 * without the pager's band, and the observer is told whenever the page's elements change.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { gridSort } from '$lib/grid/sort-state.svelte';

const wall = vi.hoisted(() => ({ reads: 0, fails: false, answer: {} as Record<string, unknown> }));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const answer = vi.fn(async (path: string) => {
		if (path === '/collections/c1/items') {
			wall.reads += 1;
			await new Promise((done) => setTimeout(done, 1));
			if (wall.fails) throw new Error('no answer');
			return wall.answer;
		}
		if (path === '/collections/c1') return { id: 'c1', name: 'Harbour', item_count: 12 };
		if (path === '/collections/c1/tags') return [];
		return { items: [], total: 0 };
	});
	return { ...real, api: { get: answer, post: answer, put: answer, del: answer } };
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
	page: {
		state: {},
		params: { id: 'c1' },
		url: new URL('http://localhost/collections/c1?tags=nothing')
	}
}));

const Page = (await import('./+page.svelte')).default;

/** What the pager's band takes of the window. */
const BAND = 48;

/* Windows, with what the rows above the body take of each, that hold another number of rows
   without the pager than with it. */
const WINDOWS = [
	[1000, 588],
	[1150, 538],
	[1200, 588],
	[1400, 588]
];

let host: HTMLElement;
let drawn: ReturnType<typeof mount>;
let room = 612;
const undo: (() => void)[] = [];

function pagers(): number {
	return host.querySelectorAll('nav.pager').length;
}

beforeEach(() => {
	wall.reads = 0;
	wall.fails = false;
	wall.answer = { items: [], total: 0, limit: 50, offset: 0, problems: [] };
	gridSort.set('newest');
	session.viewer = { role: 'admin' } as Viewer;
	host = document.createElement('div');
	document.body.append(host);

	const sizes = { clientWidth: () => 2068, clientHeight: () => room - BAND * pagers() };
	for (const [name, get] of Object.entries(sizes)) {
		const was = Object.getOwnPropertyDescriptor(HTMLElement.prototype, name);
		Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get });
		undo.push(() => {
			if (was) Object.defineProperty(HTMLElement.prototype, name, was);
			else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
		});
	}

	const told = new Set<() => void>();
	vi.stubGlobal(
		'ResizeObserver',
		class {
			#tell: () => void;
			constructor(tell: (entries: unknown[]) => void) {
				this.#tell = () => tell([]);
			}
			observe() {
				told.add(this.#tell);
			}
			unobserve() {}
			disconnect() {
				told.delete(this.#tell);
			}
		}
	);
	let before = 0;
	const watch = new MutationObserver(() => {
		if (pagers() === before) return;
		before = pagers();
		for (const tell of told) tell();
	});
	watch.observe(host, { childList: true, subtree: true });
	undo.push(() => watch.disconnect());
});

afterEach(() => {
	void unmount(drawn);
	host.remove();
	for (const one of undo.splice(0)) one();
	vi.unstubAllGlobals();
	session.viewer = undefined;
});

/** The page opened, and the reads made by the time it settled and as long again after. */
async function readsOnOpening(): Promise<number[]> {
	drawn = mount(Page, { target: host });
	const seen: number[] = [];
	for (let turn = 1; turn <= 60; turn += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 2));
		if (turn % 30 === 0) seen.push(wall.reads);
	}
	return seen;
}

const REASON = 'This search has more than 3 filters, so remove some filters to search again.';

it.each(WINDOWS)('in a window %i high, a filter nothing matches', async (tall, above) => {
	room = tall - above;
	expect(await readsOnOpening()).toEqual([1, 1]);
	expect(pagers()).toBe(0);
	expect(host.textContent).toContain('No file here matches everything you picked');
});

it.each(WINDOWS)('in a window %i high, a search refused whole', async (tall, above) => {
	room = tall - above;
	wall.answer = {
		...wall.answer,
		problems: [{ field: '', value: '', reason: REASON, kind: 'too_many' }]
	};
	expect(await readsOnOpening()).toEqual([1, 1]);
	expect(host.textContent).toContain(REASON);
	// A refused search is named, never called an empty wall.
	expect(host.textContent).not.toContain('No file here matches');
});

it.each(WINDOWS)('in a window %i high, a read that failed', async (tall, above) => {
	room = tall - above;
	wall.fails = true;
	expect(await readsOnOpening()).toEqual([1, 1]);
	expect(host.textContent).toContain("This Collection couldn't be loaded.");
});
