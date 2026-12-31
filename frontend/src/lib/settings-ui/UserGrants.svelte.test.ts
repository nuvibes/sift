/* What a User can see: the headline, the kinds with their counts, a kind opened on its things a
 * page at a time, what's restricted for them, and the one line an admin gets instead. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';
import UserGrants from './UserGrants.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async () => {
	const actual = await vi.importActual<typeof import('$lib/api/client')>('$lib/api/client');
	return { ...actual, api: { get: mocks.get, put: vi.fn(), post: vi.fn(), del: vi.fn() } };
});
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const NOW = Math.floor(Date.now() / 1000);

const GUEST = {
	user_id: 'u2',
	username: 'sam',
	role: 'guest',
	files: 1234,
	hidden_files: 3,
	kinds: [
		{ kind: 'person', shared: 2, restricted: 0 },
		{ kind: 'root', shared: 1, restricted: 0 },
		{ kind: 'folder', shared: 0, restricted: 1 },
		{ kind: 'item', shared: 120, restricted: 0 }
	]
};

function thing(id: string | null, extra: Record<string, unknown> = {}) {
	return {
		id,
		name: `name ${id}`,
		within: null,
		place: null,
		created_at: NOW - 3 * 86400,
		files: 7,
		hidden_files: 0,
		hidden: false,
		restricted: false,
		...extra
	};
}

let host: HTMLElement;
let asked: { path: string; query: Record<string, unknown> }[] = [];

function answer(summary: unknown, pages: Record<string, unknown[]> = {}) {
	mocks.get.mockImplementation((path: string, options?: { query?: Record<string, unknown> }) => {
		const query = options?.query ?? {};
		asked.push({ path, query });
		if (path === '/sharing/granted') return Promise.resolve(summary);
		const key = `${query.effect}:${query.kind}:${query.offset}`;
		return Promise.resolve({ items: pages[key] ?? [] });
	});
}

async function settle(): Promise<void> {
	for (let i = 0; i < 4; i += 1) {
		flushSync();
		await tick();
	}
	await new Promise((resolve) => setTimeout(resolve, 0));
	flushSync();
}

async function show(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	mount(UserGrants, { target: host, props: { user: 'u2' } });
	await settle();
}

function text(): string {
	return (host.textContent ?? '').replace(/\s+/g, ' ');
}

/** Open one kind's row by the arrow its toggle label names. */
async function open(many: string, nth = 0): Promise<void> {
	const arrows = [...host.querySelectorAll('button')].filter(
		(one) => one.getAttribute('aria-label') === `Show more: ${many}`
	);
	expect(arrows.length, `no arrow for ${many}`).toBeGreaterThan(nth);
	arrows[nth].click();
	await settle();
}

beforeEach(() => {
	mocks.get.mockReset();
	asked = [];
});

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

describe('what a guest can see', () => {
	it('says the files they can see in one line, and the ones in their Hidden', async () => {
		answer(GUEST);
		await show();
		expect(text()).toContain(
			`sam can see ${(1234).toLocaleString()} files. This guest hid 3 more.`
		);
	});

	it('lists each kind shared with them once, with its count, in the kinds order', async () => {
		answer(GUEST);
		await show();
		const words = text();
		expect(words).toContain('Shared with this guest');
		expect(words.indexOf('Library folders')).toBeLessThan(words.indexOf('People'));
		expect(words.indexOf('People')).toBeLessThan(words.indexOf('Single files'));
		expect(words).toContain('120');
		// Nothing was read for a kind nobody opened.
		expect(asked.filter((one) => one.path === '/sharing/granted/things')).toEqual([]);
	});

	it('opens a kind on its things, each linked to its page with Edit sharing at the end', async () => {
		answer(GUEST, {
			'share:person:0': [thing('p1', { hidden: true }), thing('p2', { restricted: true })]
		});
		await show();
		await open('People');
		expect(asked.at(-1)?.query).toMatchObject({ user: 'u2', kind: 'person', effect: 'share' });
		const link = host.querySelector<HTMLAnchorElement>('a[href="/people/p1"]');
		expect(link?.textContent).toBe('name p1');
		expect(text()).toContain('7 files. Shared 3 days ago. Hidden by this guest');
		expect(text()).toContain('Some or all of these files are restricted');
		const edits = [...host.querySelectorAll('button')].filter((one) =>
			(one.getAttribute('aria-label') ?? '').startsWith('Edit sharing for')
		);
		expect(edits.map((one) => one.getAttribute('aria-label'))).toEqual([
			'Edit sharing for name p1',
			'Edit sharing for name p2'
		]);
	});

	it("says a thing in the reading admin's locked Hidden by its kind, with no way to it", async () => {
		answer(GUEST, {
			'share:person:0': [thing(null, { name: null }), thing(null, { name: null }), thing('p2')]
		});
		await show();
		await open('People');
		expect(text()).toContain('In your Hidden');
		expect(host.querySelectorAll('a[href^="/people/"]').length).toBe(1);
		const edits = [...host.querySelectorAll('button')].filter((one) =>
			(one.getAttribute('aria-label') ?? '').startsWith('Edit sharing for')
		);
		expect(edits.map((one) => one.getAttribute('aria-label'))).toEqual([
			'Edit sharing for name p2'
		]);
	});

	it('opens a library folder at its place in Browse', async () => {
		answer(GUEST, { 'share:root:0': [thing('r1', { place: 'f9', name: 'Pictures' })] });
		await show();
		await open('Library folders');
		expect(host.querySelector('a[href="/browse?in=f9"]')?.textContent).toBe('Pictures');
	});

	it('pages a long kind with the numbered pager, never an inner scroll', async () => {
		const first = Array.from({ length: 50 }, (_, at) => thing(`i${at}`));
		const second = Array.from({ length: 50 }, (_, at) => thing(`j${at}`));
		answer(GUEST, { 'share:item:0': first, 'share:item:50': second });
		await show();
		await open('Single files');
		expect(host.querySelector('a[href="/asset/i0"]')).not.toBeNull();
		const next = [...host.querySelectorAll('button')].find((one) =>
			/next/i.test(one.getAttribute('aria-label') ?? one.textContent ?? '')
		);
		expect(next, 'no pager').toBeDefined();
		next?.click();
		await settle();
		expect(asked.at(-1)?.query).toMatchObject({ kind: 'item', offset: 50, limit: 50 });
		expect(host.querySelector('a[href="/asset/j0"]')).not.toBeNull();
	});

	it("lists what's restricted under Can't see, plainly as a grant is", async () => {
		answer(GUEST, {
			'restrict:folder:0': [thing('f1', { name: 'inner', within: 'Pictures', place: 'f1' })]
		});
		await show();
		expect(text()).toContain("Can't see");
		expect(text()).toContain('Restricted always overrides Shared');
		await open('Folders');
		expect(asked.at(-1)?.query).toMatchObject({ kind: 'folder', effect: 'restrict' });
		expect(text()).toContain('In Pictures');
		expect(text()).toContain('Restricted 3 days ago');
	});

	it('says so when nothing is shared or restricted', async () => {
		answer({ ...GUEST, files: 0, hidden_files: 0, kinds: [] });
		await show();
		expect(text()).toContain('sam can see 0 files.');
		expect(text()).toContain("You haven't shared anything with this guest yet.");
		expect(text()).toContain("You haven't restricted anything for this guest.");
	});

	it('names everything in the library when that is what was shared', async () => {
		answer({ ...GUEST, kinds: [{ kind: 'global', shared: 1, restricted: 0 }] });
		await show();
		expect(text()).toContain('Everything in the library');
		expect(text()).toContain("You haven't restricted anything for this guest.");
	});
});

describe('an admin', () => {
	it('gets one line instead of a list', async () => {
		answer({ ...GUEST, role: 'admin', kinds: [] });
		await show();
		expect(text()).toContain('Admins can see everything in the library');
		expect(text()).not.toContain('Shared with this guest');
	});
});

describe('a read that fails', () => {
	it('says so in a sentence', async () => {
		mocks.get.mockRejectedValue(new Error('down'));
		await show();
		expect(text()).toContain("Sift couldn't load what this guest can see.");
	});
});
