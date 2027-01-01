import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

import LinkedPanel from './LinkedPanel.svelte';

function link(over: Record<string, unknown> = {}) {
	return {
		subject: 'person',
		id: 'p-1',
		name: 'Nadia Vance',
		box_id: 'box-1',
		box: 'StashDB',
		known_as: 'Nadia Vance',
		fetched_at: 0,
		said: [piece('StashDB was linked and had nothing new to fill in')],
		...over
	};
}

function piece(text: string, over: Record<string, unknown> = {}) {
	return { text, kind: null, id: null, href: null, gone: false, rest: [], lead: '', ...over };
}

function ledger(over: Record<string, unknown> = {}) {
	return { items: [link()], total: 1, files: 0, ...over };
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.get.mockResolvedValue(ledger());
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
});

async function draw(props: Record<string, unknown> = {}): Promise<void> {
	drawn = mount(LinkedPanel, { target: host, props }) as Record<string, unknown>;
	flushSync();
	await tick();
	await tick();
	flushSync();
}

it('draws a row per link, with which box said it', async () => {
	await draw();

	expect(words(host)).toContain('Nadia Vance');
	expect(words(host)).toContain('StashDB');
});

it('names the kind of thing each row is, for anybody who cannot see the glyph', async () => {
	mocks.get.mockResolvedValue(ledger({ items: [link({ subject: 'site' })] }));

	await draw();

	expect(host.querySelector('.kind')?.getAttribute('aria-label')).toBe('Site');
});

it('says the other name a box goes by, and never twice', async () => {
	mocks.get.mockResolvedValue(ledger({ items: [link({ known_as: 'N. Vance' })] }));
	await draw();
	expect(words(host)).toContain('as N. Vance');

	if (drawn) unmount(drawn);
	host.remove();
	host = document.createElement('div');
	document.body.append(host);
	mocks.get.mockResolvedValue(ledger({ items: [link({ known_as: 'Nadia Vance' })] }));
	await draw();
	expect(words(host)).not.toContain('as Nadia Vance');
});

it('says which number counts files and which counts subjects', async () => {
	mocks.get.mockResolvedValue(ledger({ files: 595 }));

	await draw();

	expect(words(host)).toContain('595 files have details from a stash-box');
	expect(words(host)).toContain('People, Sites and Tags linked to a stash-box');
});

it('counts one file in the singular', async () => {
	mocks.get.mockResolvedValue(ledger({ files: 1 }));

	await draw();

	expect(words(host)).toContain('1 file has details');
});

it('says nothing has been enriched rather than drawing an empty list', async () => {
	mocks.get.mockResolvedValue(ledger({ items: [], total: 0 }));

	await draw();

	expect(words(host)).toContain('No stash-box links yet');
});

it('says so when the ledger could not be read, rather than looking empty', async () => {
	mocks.get.mockRejectedValue(new Error('nope'));

	await draw();

	expect(words(host)).toContain("couldn't load enriched records");
});

it('reads which kind it shows from the address, so the way back keeps it', async () => {
	const { page } = await import('$app/state');
	const was = page.url;
	try {
		Object.assign(page, { url: new URL('http://localhost/organize/linked?kind=site') });
		await draw();
		expect(mocks.get.mock.calls.at(-1)?.[1]?.query?.subject).toBe('site');

		if (drawn) unmount(drawn);
		drawn = null;
		Object.assign(page, { url: new URL('http://localhost/organize/linked?kind=toString') });
		await draw();
		expect(mocks.get.mock.calls.at(-1)?.[1]?.query?.subject).toBe('');
	} finally {
		Object.assign(page, { url: was });
	}
});

it('publishes a pager to the frame and takes it back down', async () => {
	const onpaging = vi.fn();
	mocks.get.mockResolvedValue(ledger({ total: 120 }));

	await draw({ onpaging });

	const published = onpaging.mock.calls.at(-1)?.[0];
	expect(published?.total).toBe(120);
	expect(published?.noun).toBe('links');

	if (drawn) unmount(drawn);
	drawn = null;
	expect(onpaging).toHaveBeenLastCalledWith(null);
});

function caret(): HTMLButtonElement | null {
	return [...host.querySelectorAll<HTMLButtonElement>('button[aria-expanded]')].find((one) =>
		one.getAttribute('aria-label')?.includes('what StashDB wrote')
	) as HTMLButtonElement | null;
}

it('says what the enrichment filled in, value by value, behind the caret', async () => {
	mocks.get.mockResolvedValue(
		ledger({
			items: [
				link({
					said: [
						piece('StashDB filled in birthdate (1991-02-02), usernames ('),
						piece('wren_k', { kind: 'username', id: 'u-1', href: '/people/p-1' }),
						piece(') and gender (Female, since changed)')
					]
				})
			]
		})
	);

	await draw();

	expect(words(host)).not.toContain('birthdate');
	expect(caret()?.getAttribute('aria-expanded')).toBe('false');

	caret()?.click();
	flushSync();

	expect(caret()?.getAttribute('aria-expanded')).toBe('true');
	expect(words(host)).toContain(
		'StashDB filled in birthdate (1991-02-02), usernames (wren_k) and gender (Female, since changed)'
	);
	const named = host.querySelector<HTMLAnchorElement>('.wrote a');
	expect(named?.textContent).toBe('wren_k');
	expect(named?.getAttribute('href')).toBe('/people/p-1');
});

it('draws the line the server sent, and builds none of its own', async () => {
	mocks.get.mockResolvedValue(
		ledger({
			items: [
				link({
					said: [piece('StashDB was linked before Sift recorded the answer')]
				})
			]
		})
	);

	await draw();
	caret()?.click();
	flushSync();

	expect(words(host)).toContain('StashDB was linked before Sift recorded the answer');
	expect(words(host).toLowerCase()).not.toContain('no record');
});
