import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import AssetGrid from './AssetGrid.svelte';
import { imports } from '$lib/library/imports.svelte';
import { capture } from '$lib/capture/capture.svelte';
import { appearance } from '$lib/theme/appearance.svelte';

const page = vi.hoisted(() => ({ items: [] as Record<string, unknown>[] }));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/browse') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => {
			if (path === '/assets') {
				return {
					items: page.items,
					total: page.items.length,
					limit: page.items.length,
					offset: 0,
					complete: true
				};
			}
			if (path === '/search/parse') return { text: '', clauses: [], terms: {}, problems: [] };
			if (path === '/assets/facets') return { facet: 'media', values: [] };
			return {};
		}),
		post: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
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

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

function file(id: string, read: boolean) {
	return {
		id,
		media_type: 'video',
		duration_ms: 4000,
		thumb: false,
		favorite: false,
		rating: 0,
		concealed: false,
		shared: false,
		...(read ? { width: 1920, height: 1080 } : {})
	};
}

beforeEach(() => {
	Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
		configurable: true,
		get: () => 1200
	});
	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get: () => 900
	});
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	page.items = [];
	imports.busy = 0;
	imports.arriving = 0;
	imports.arrivingFile = null;
	appearance.importingTiles = false;
	capture.imports = [];
});

async function settle() {
	flushSync();
	await Promise.resolve();
	await Promise.resolve();
	flushSync();
}

async function wall() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(AssetGrid, {
		target: host,
		props: { query: {}, title: 'Files', empty: 'Nothing here' }
	});
	await settle();
	await settle();
	return host;
}

describe('the header while files arrive', () => {
	it('names and links the one file, and counts several', async () => {
		imports.arriving = 1;
		imports.arrivingFile = { id: 'f1', name: 'clip.mp4' };
		const where = await wall();
		const line = () => where.querySelector('.working .what')!;
		expect(line().textContent?.replace(/\s+/g, ' ').trim()).toBe('Importing clip.mp4');
		expect(line().querySelector('a')?.getAttribute('href')).toBe('/asset/f1');

		imports.arriving = 2;
		imports.arrivingFile = null;
		flushSync();
		expect(line().textContent?.replace(/\s+/g, ' ').trim()).toBe('Importing 2 files');
	});

	it('says how many of a large import, past any page of the tasks', async () => {
		imports.arriving = 1200;
		const where = await wall();
		const line = where.querySelector('.working .what')!.textContent;
		expect(line?.replace(/\s+/g, ' ').trim()).toBe('Importing 1,200 files');
	});
});

describe('a tile with no picture', () => {
	it('says it is importing while work really is arriving', async () => {
		appearance.importingTiles = true;
		imports.busy = 3;
		page.items = [file('a', false)];

		const where = await wall();

		expect(where.textContent, 'nothing said work was happening').toContain('Importing');
	});

	it('stops saying so the moment nothing is arriving', async () => {
		imports.busy = 0;
		page.items = [file('a', false)];

		const where = await wall();

		expect(where.textContent, 'the tile promised work that is not coming').not.toContain(
			'Importing'
		);
	});

	it('says a file nobody has read has not been read', async () => {
		imports.busy = 0;
		page.items = [file('a', false)];

		await wall();

		expect(host.querySelector('[aria-label="Not processed yet"]')).not.toBeNull();
		expect(host.textContent, 'the tile said nothing a person could read').toContain(
			'Not processed yet'
		);
	});

	it('says a file that HAS been read is only missing its picture', async () => {
		imports.busy = 0;
		page.items = [file('a', true)];

		await wall();

		expect(host.querySelector('[aria-label="No thumbnail yet"]')).not.toBeNull();
		expect(host.querySelector('[aria-label="Not processed yet"]')).toBeNull();
	});
});

describe('Importing tiles, turned off', () => {
	it('keeps the file on the wall as the quiet tile, while its picture is on its way', async () => {
		imports.busy = 3;
		page.items = [file('a', false), file('b', true)];

		await wall();

		expect(host.querySelectorAll('[data-tile-id]')).toHaveLength(2);
		expect(host.querySelector('[aria-label="Not processed yet"]')).not.toBeNull();
		expect(host.querySelector('[aria-label="No thumbnail yet"]')).not.toBeNull();
		expect(host.querySelector('.shimmer, [aria-label="Importing"]')).toBeNull();
	});

	it('draws no placeholder for a file handed over, and one once turned on', async () => {
		capture.imports = [{ id: 'j1', name: 'clip.mp4' }] as typeof capture.imports;
		await wall();
		expect(host.querySelector('.skeleton')).toBeNull();
		expect(host.textContent, 'an empty wall says so').toContain('Nothing here');

		appearance.importingTiles = true;
		flushSync();
		expect(host.querySelector('[aria-label="Importing clip.mp4"]')).not.toBeNull();
		expect(host.textContent).not.toContain('Nothing here');
	});
});

describe('a tile whose file Sift cannot reach', () => {
	function gone(id: string) {
		return { ...file(id, true), unreachable: true };
	}

	it('wears the gone mark and says so, while other work is arriving', async () => {
		imports.busy = 3;
		page.items = [gone('g')];

		await wall();

		expect(
			host.querySelector('.centre-mark .mark.gone'),
			'the gone mark was not drawn'
		).not.toBeNull();
		expect(host.textContent, 'it promised an import that cannot happen').not.toContain('Importing');
		expect(host.querySelector('[aria-label="Sift can\'t open this file"]')).not.toBeNull();
	});

	it('and when nothing is arriving, rather than promising a picture', async () => {
		imports.busy = 0;
		page.items = [gone('g')];

		await wall();

		expect(
			host.querySelector('.centre-mark .mark.gone'),
			'the gone mark was not drawn'
		).not.toBeNull();
		expect(host.querySelector('[aria-label="No thumbnail yet"]')).toBeNull();
		expect(host.textContent).toContain("Sift can't open this file");
	});

	it('keeps the marks it carries', async () => {
		imports.busy = 3;
		page.items = [{ ...gone('g'), views: 3, hidden: true }];

		await wall();

		expect(host.querySelector('.centre-mark .mark.gone')).not.toBeNull();
		expect(host.querySelector('.marks .seen .tally')?.textContent).toBe('3');
		expect(host.querySelector('.marks button.vaulted'), 'the Hidden mark').not.toBeNull();
	});

	it('leaves a reachable file with no picture exactly as it was', async () => {
		appearance.importingTiles = true;
		imports.busy = 3;
		page.items = [file('a', true)];

		await wall();

		expect(host.querySelector('.mark.gone')).toBeNull();
		expect(host.textContent).toContain('Importing');
	});
});
