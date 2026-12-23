/* Before its row and its files have answered, a collection's header says nothing it would take
 * back: no stand-in name, no letter for that name and no "0 files". */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const row = vi.hoisted(() => ({
	answers: false,
	value: { id: 'c1', name: 'Quillhouse picks', item_count: 14, size_bytes: 2048, art: null }
}));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const unanswered = vi.fn(() => new Promise(() => {}));
	// Only the row answers, and only when a test asks it to; the files never do.
	const get = vi.fn((path: string) =>
		row.answers && path === '/collections/c1' ? Promise.resolve(row.value) : unanswered()
	);
	return {
		...real,
		api: { get, post: unanswered, put: unanswered, del: unanswered }
	};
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
		url: new URL('http://localhost/collections/c1')
	}
}));

const { session } = await import('$lib/shell/session.svelte');
const { words } = await import('$lib/design/testing.svelte');
const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	row.answers = false;
	session.viewer = undefined;
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
});

async function open(): Promise<string> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	for (let turn = 0; turn < 10; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	return (host.textContent ?? '').replace(/\s+/g, ' ');
}

it('draws no stand-in name, letter or count while nothing has answered', async () => {
	const said = await open();
	expect(said).not.toContain('Collection ');
	expect(said).not.toMatch(/\b0 files\b/);
	const letters = [...host!.querySelectorAll('.monogram')].map((one) => one.textContent?.trim());
	expect(letters.every((one) => !one)).toBe(true);
});

it('offers nothing to act on until it knows what it is about', async () => {
	session.viewer = { id: 'u1', username: 'wren', role: 'admin' } as typeof session.viewer;
	const offered = () => {
		const buttons = [...host!.querySelectorAll('button')].map((one) => words(one));
		return [
			host!.querySelector('.opinions') !== null,
			buttons.some((one) => /Options/.test(one)),
			buttons.some((one) => /Add tag/.test(one))
		];
	};
	await open();
	expect(offered()).toEqual([false, false, false]);
	unmount(drawn!);
	host!.remove();

	row.answers = true;
	await open();
	expect(offered()).toEqual([true, true, true]);
	expect(host!.querySelector('[aria-label="Quillhouse picks: not rated"]')).not.toBeNull();
});

it('counts from the row while the files are still on their way, never 0', async () => {
	row.answers = true;
	const said = await open();
	expect(said).toContain('14 files');
	expect(said).not.toMatch(/\b0 files\b/);
});
