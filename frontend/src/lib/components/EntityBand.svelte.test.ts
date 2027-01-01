import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import EntityBand from './EntityBand.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

const originalFetch = globalThis.fetch;

function json(body: unknown): Response {
	return new Response(JSON.stringify(body), {
		status: 200,
		headers: { 'content-type': 'application/json' }
	});
}

function people(howMany: number) {
	return Array.from({ length: howMany }, (_, at) => ({
		field: 'people',
		value: `Juniper ${at}`,
		count: at,
		detail: null,
		opens: null,
		id: `p${at}`
	}));
}

function serving(items: unknown[]) {
	globalThis.fetch = vi.fn(async (url: URL | RequestInfo): Promise<Response> => {
		const path = new URL(String(url), 'http://sift.test').pathname;
		if (path.endsWith('/search/named')) return json({ items });
		if (path.endsWith('/assets')) return json({ items: [], total: 0 });
		if (path.includes('/related/')) return json({ files: 4, tags: 2 });
		if (path.includes('/stash-boxes/links/')) return json({ links: [] });
		if (path.startsWith('/api/people/')) return json({ pmv_creator: false });
		return json({});
	}) as unknown as typeof fetch;
}

async function settle(times = 4) {
	for (let round = 0; round < times; round += 1) {
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host?.remove();
	globalThis.fetch = originalFetch;
});

describe('the Favorites strip', () => {
	it("marks a file Sift can't connect to, and doesn't say it is importing", async () => {
		const gone = {
			id: 'f1',
			media_type: 'video',
			width: 1920,
			height: 1080,
			thumb: false,
			unreachable: true
		};
		globalThis.fetch = vi.fn(async (url: URL | RequestInfo): Promise<Response> => {
			const path = new URL(String(url), 'http://sift.test').pathname;
			return json({ items: path.endsWith('/assets') ? [gone] : [], total: 1 });
		}) as unknown as typeof fetch;
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		expect(host.querySelector('.strip .centre-mark .gone')).not.toBeNull();
		expect(host.querySelector('.strip')?.textContent).toContain("Sift can't open this file");
		expect(host.textContent).not.toContain('Importing');
	});
});

describe('the band of things called something', () => {
	it('shows four of a kind and no more, whatever the word matched', async () => {
		serving(people(9));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		expect(host.querySelectorAll('li')).toHaveLength(4);
	});

	it('offers the way to the rest as the same quiet control the bar clears with', async () => {
		serving(people(9));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		const more = [...host.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Open in People'
		);
		expect(more?.className).toContain('quiet');
	});

	it('and does not offer it when there is nothing behind it', async () => {
		serving(people(3));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		const more = [...host.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === 'Open in People'
		);
		expect(more).toBeUndefined();
	});

	it('draws each thing as the chip the player draws it as, cover and all', async () => {
		serving(people(2));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		const covers = [...host.querySelectorAll('li img')].map((one) => one.getAttribute('src'));
		expect(covers).toEqual(['/api/people/p0/cover', '/api/people/p1/cover']);
	});

	it("answers a word that is a song's name with the song, leading to its page", async () => {
		serving([
			{ field: 'songs', value: 'Lantern Hum', count: 3, detail: null, opens: null, id: 'g1' }
		]);
		drawn = mount(EntityBand, { target: host, props: { word: 'lantern' } });
		await settle();

		const chip = host.querySelector<HTMLAnchorElement>('li a[href="/songs/g1"]');
		expect(chip?.textContent).toContain('Lantern Hum');
		expect(host.textContent).toContain('Music');
	});

	it('draws a tag the same way', async () => {
		serving([{ field: 'tags', value: 'beach', count: 4, detail: null, opens: null, id: 't1' }]);
		drawn = mount(EntityBand, { target: host, props: { word: 'beach' } });
		await settle();

		expect(host.querySelector('li img')?.getAttribute('src')).toBe('/api/tags/t1/cover');
	});

	it('groups the count on a row the way every other count on screen is grouped', async () => {
		serving([{ field: 'tags', value: 'beach', count: 12345, detail: null, opens: null, id: 't1' }]);
		drawn = mount(EntityBand, { target: host, props: { word: 'beach' } });
		await settle();

		expect(host.querySelector('.count')?.textContent).toBe((12345).toLocaleString());
	});

	it('names the cover in the address, so the browser may keep the picture', async () => {
		serving([
			{
				field: 'people',
				value: 'Juniper 0',
				count: 1,
				detail: null,
				opens: null,
				id: 'p0',
				art: '7',
				cover_asset_id: 'a1',
				cover_upload_id: null,
				cover_at_ms: 1500,
				icon: null
			}
		]);
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		expect(host.querySelector('li img')?.getAttribute('src')).toBe(
			'/api/people/p0/cover?v=7.a1.1500'
		);
	});

	it("names a Site's shipped logo while nobody has chosen it a picture", async () => {
		serving([
			{
				field: 'sites',
				value: 'Northlight Raw',
				count: 3,
				detail: null,
				opens: null,
				id: 's1',
				art: '7',
				cover_asset_id: null,
				cover_upload_id: null,
				cover_at_ms: null,
				icon: 'dev-0123456789abcdef'
			}
		]);
		drawn = mount(EntityBand, { target: host, props: { word: 'north' } });
		await settle();

		expect(host.querySelector('li img')?.getAttribute('src')).toBe(
			'/api/sites/s1/cover?v=7.dev-0123456789abcdef'
		);
	});

	it('goes to the thing itself, not to the library narrowed to it', async () => {
		serving(people(1));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		expect(host.querySelector('li a')?.getAttribute('href')).toBe('/people/p0');
	});

	it('opens the same card on a hovered chip that the popout player draws', async () => {
		serving(people(1));
		drawn = mount(EntityBand, { target: host, props: { word: 'juniper' } });
		await settle();

		const trigger = host.querySelector('li .hovered');
		expect(trigger).not.toBeNull();
		trigger?.dispatchEvent(new MouseEvent('pointerenter', { bubbles: false }));
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.preview')) throw new Error('no card yet');
		});

		const inside = [...document.querySelectorAll('.preview a')].map((one) =>
			one.getAttribute('href')
		);
		expect(inside).toContain('/people/p0');
	});

	it('opens no card on a folder, which has no page to preview', async () => {
		serving([{ field: 'in', value: 'beach trip', count: 4, detail: null, opens: null, id: null }]);
		drawn = mount(EntityBand, { target: host, props: { word: 'beach' } });
		await settle();

		expect(host.querySelector('li .hovered')).toBeNull();
	});

	it('sends a folder to the library narrowed to it, because a folder has no page', async () => {
		serving([{ field: 'in', value: 'beach trip', count: 4, detail: null, opens: null, id: null }]);
		drawn = mount(EntityBand, { target: host, props: { word: 'beach' } });
		await settle();

		const link = host.querySelector('li a');
		expect(link?.getAttribute('href')).toBe('/browse?q=in%3A%22beach%20trip%22');
		expect(link?.querySelector('img')).toBeNull();
	});

	it('asks again when Hidden shuts, so the strip cannot draw what the wall withholds', async () => {
		let shut = false;
		const file = { id: 'f1', media_type: 'image', width: 4, height: 3, thumb: true, art: 'a1' };
		const asked: string[] = [];
		globalThis.fetch = vi.fn(async (url: URL | RequestInfo): Promise<Response> => {
			const where = new URL(String(url), 'http://sift.test');
			asked.push(where.pathname);
			if (where.pathname.endsWith('/search/named')) return json({ items: [] });
			const item = shut ? { id: 'f1', media_type: '', concealed: true } : file;
			return json({ items: [item], total: 1 });
		}) as unknown as typeof fetch;
		drawn = mount(EntityBand, { target: host, props: { word: 'harbour' } });
		await settle();
		expect(host.querySelector('.strip img')).not.toBeNull();

		shut = true;
		libraryChanges.changed();
		await settle();

		expect(asked.filter((path) => path.endsWith('/assets'))).toHaveLength(2);
		expect(asked.filter((path) => path.endsWith('/search/named'))).toHaveLength(2);
		expect(host.querySelector('.strip img')).toBeNull();
		expect(host.querySelector('.strip .concealed')).not.toBeNull();
	});

	it('asks for its favourites without the total it never shows', async () => {
		const asked: URL[] = [];
		globalThis.fetch = vi.fn(async (url: URL | RequestInfo): Promise<Response> => {
			const where = new URL(String(url), 'http://sift.test');
			asked.push(where);
			if (where.pathname.endsWith('/search/named')) return json({ items: [] });
			return json({ items: [], total: 0 });
		}) as unknown as typeof fetch;
		drawn = mount(EntityBand, { target: host, props: { word: 'harbour' } });
		await settle();

		const strip = asked.filter((where) => where.pathname.endsWith('/assets'));
		expect(strip).toHaveLength(1);
		expect(strip[0].searchParams.get('counted')).toBe('false');
		expect(strip[0].searchParams.get('limit')).toBe('8');
	});
});
