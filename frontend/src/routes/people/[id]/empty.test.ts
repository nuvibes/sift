/* A person's page on its way, and one on no file yet. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { session } from '$lib/shell/session.svelte';

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const person = { id: 'p1', name: 'Anouk Vestergaard', asset_count: 0, size_bytes: 0 };
	const nothing = { items: [], links: [], subjects: {}, total: 0, limit: 50, offset: 0 };
	const get = vi.fn(async (path: string) =>
		path === '/people/p1' ? person : Object.assign([], nothing)
	);
	const unanswered = vi.fn(() => new Promise(() => {}));
	return { ...real, api: { get, post: unanswered, put: unanswered, del: unanswered } };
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
	page: { state: {}, params: { id: 'p1' }, url: new URL('http://localhost/people/p1') }
}));

const Page = (await import('./+page.svelte')).default;

let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	session.viewer = undefined;
});

async function open(): Promise<string> {
	session.viewer = { id: 'u1', username: 'admin', role: 'admin' } as typeof session.viewer;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Page, { target: host });
	flushSync();
	const first = host.innerHTML;
	for (let round = 0; round < 12; round += 1) {
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}
	return first;
}

it('stands the head, the tabs and the wall while the person is on the way', async () => {
	const first = await open();
	for (const part of ['class="picture', 'class="tabs', 'class="tiles', 'aria-busy="true"'])
		expect(first.replaceAll('bone picture', 'picture'), part).toContain(part);
});

it('says where files are added to somebody on none', async () => {
	await open();
	expect(host?.textContent).toContain('On no files');
	const empty = host?.querySelector('.empty');
	expect(empty?.textContent).toContain('No files show this person yet');
	expect(empty?.textContent).toContain('Select files in Browse and add them to this person.');
	expect(empty?.querySelector('button')?.textContent).toContain('Open Browse');
});
