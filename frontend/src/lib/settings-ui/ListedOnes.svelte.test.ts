/* The page a count opens: each thing by its name, which is the way to it, a few at a time. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import ListedOnes, { type ListedOne } from './ListedOnes.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';

let host: HTMLElement;
const drawn: Record<string, unknown>[] = [];

afterEach(() => {
	for (const one of drawn.splice(0)) void unmount(one);
	drilldown.close();
	host?.remove();
});

function open(kind: 'asset' | 'folder', load: (limit: number, offset: number) => Promise<unknown>) {
	host = document.createElement('div');
	document.body.append(host);
	const children = createRawSnippet(() => ({ render: () => '<span>Show which</span>' }));
	drawn.push(mount(DrilldownPage, { target: host, props: { behind: 'Tasks' } }));
	drawn.push(
		mount(ListedOnes, {
			target: host,
			props: { title: 'Files', door: 'Show which', kind, load: load as never, children }
		})
	);
	press('Show which');
}

function press(words: string): void {
	[...host.querySelectorAll('button')].find((one) => one.textContent?.includes(words))!.click();
	flushSync();
}

const file = (at: number): ListedOne => ({ key: `k${at}`, id: `A${at}`, name: `${at}.mp4` });
const links = () => [...host.querySelectorAll('a[href]')].map((one) => one.getAttribute('href'));

it('links each file by name, and names none it was not told', async () => {
	open('asset', async () => ({
		total: 2,
		items: [
			{ ...file(1), why: 'The disk was busy.' },
			{ key: 'k2', id: null, name: null }
		]
	}));

	await vi.waitFor(() => expect(links()).toEqual(['/asset/A1']));
	expect(host.querySelector('.why')?.textContent).toBe('The disk was busy.');
	expect(host.textContent).toContain('A file');
});

it('links a library folder to its files', async () => {
	open('folder', async () => ({ total: 1, items: [{ key: 'F1', id: 'F1', name: 'Films' }] }));
	await vi.waitFor(() => expect(links()).toEqual(['/browse?in=F1']));
});

it('draws a few, then reads on from what it holds', async () => {
	const load = vi.fn(async (_limit: number, offset: number) => ({
		total: 7,
		items: Array.from({ length: 7 }, (_one, at) => file(at)).slice(offset, offset + 6)
	}));
	open('asset', load);

	await vi.waitFor(() => expect(links()).toHaveLength(5));
	press('Show 2 more');
	await vi.waitFor(() => expect(links()).toHaveLength(7));
	expect(load.mock.calls.map(([, offset]) => offset)).toEqual([0, 6]);
});

it('says so where the list could not be read, and where nothing is left on it', async () => {
	open('asset', () => Promise.reject(new Error('down')));
	await vi.waitFor(() => expect(host.textContent).toContain("Couldn't load the list."));
	void unmount(drawn.pop()!);
	void unmount(drawn.pop()!);
	host.remove();
	open('asset', async () => ({ total: 0, items: [] }));
	await vi.waitFor(() => expect(host.textContent).toContain('Nothing is left on this list.'));
});
