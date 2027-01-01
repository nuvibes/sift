import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import copiesPanelSource from './CopiesPanel.svelte?raw';
import { flushSync, mount, unmount } from 'svelte';
import type { Copy, Redundancy } from '$lib/settings-ui/maintenance-state.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const shared = vi.hoisted(() => ({
	fillReclaim: vi.fn(async (_paging: unknown) => false),
	release: vi.fn(async () => undefined),
	releaseMany: vi.fn(async (_going: unknown) => ({
		released: 0,
		refused: 0,
		refused_copies: [] as { asset_id: string; location_id: string }[]
	})),
	openAsset: vi.fn(),
	built: [] as unknown[],
	arrange: (_one: unknown) => {}
}));

vi.mock('$lib/settings-ui/maintenance-state.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/settings-ui/maintenance-state.svelte')>();
	class Fake extends real.Maintenance {
		constructor() {
			super();
			shared.arrange(this);
			shared.built.push(this);
		}
		fillReclaim = shared.fillReclaim;
		release = shared.release;
		releaseMany = shared.releaseMany;
	}
	return { ...real, Maintenance: Fake };
});

vi.mock('$lib/organize/organize.svelte', () => ({ answered: { changed: vi.fn() } }));
vi.mock('$lib/organize/extra-copies.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/organize/extra-copies.svelte')>();
	class Quiet extends real.ExtraCopies {
		load = async () => {};
	}
	return { ...real, ExtraCopies: Quiet };
});
vi.mock('$lib/player/asset-view', () => ({ openAsset: shared.openAsset }));

import CopiesPanel from './CopiesPanel.svelte';

type Store = import('$lib/settings-ui/maintenance-state.svelte').Maintenance;

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let store: Store;

function copy(id: string, bytes: number): Copy {
	return {
		location_id: id,
		root_id: 'root',
		rel_path: `${id}.mp4`,
		filename: `${id}.mp4`,
		size_bytes: bytes,
		path: `Videos/${id}.mp4`
	};
}

function asset(over: Partial<Redundancy> = {}): Redundancy {
	return {
		asset_id: 'asset-a',
		media_type: 'video',
		width: 1920,
		height: 1080,
		duration_ms: 1000,
		copies: [copy('here', 2000), copy('there', 1000)],
		reclaimable_bytes: 1000,
		art: null,
		...over
	};
}

function draw(arrange: (one: Store) => void): HTMLElement {
	shared.arrange = arrange as (one: unknown) => void;
	shared.built.length = 0;
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(CopiesPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	store = shared.built[0] as Store;
	return host;
}

function pressed(words: string, at = 0): void {
	const found = [...host.querySelectorAll<HTMLButtonElement>('.file button')].filter((one) =>
		one.textContent?.includes(words)
	);
	found[at]?.click();
	flushSync();
}

function lit(): string[] {
	return [...host.querySelectorAll('.file.keeping .name')].map((one) => one.textContent ?? '');
}

beforeEach(() => {
	shared.fillReclaim.mockClear();
	shared.releaseMany.mockClear();
});

afterEach(() => {
	if (mounted) unmount(mounted, { outro: false });
	mounted = null;
	host?.remove();
});

it('lights the largest copy when nobody has said otherwise', () => {
	draw((one) => {
		one.redundancies = [asset()];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	expect(lit()).toEqual(['here.mp4']);
});

it('moves the mark when a different copy is chosen, and writes nothing', () => {
	draw((one) => {
		one.redundancies = [asset()];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	pressed('Keep this one instead');

	expect(lit()).toEqual(['there.mp4']);
	expect(shared.release).not.toHaveBeenCalled();
	expect(shared.releaseMany).not.toHaveBeenCalled();
});

it('and the page press then keeps what is lit rather than what the rule chose', async () => {
	draw((one) => {
		one.redundancies = [asset()];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	pressed('Keep this one instead');
	[...host.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => one.textContent?.includes('Delete the 1 extra'))
		?.click();
	flushSync();
	[...document.querySelectorAll<HTMLButtonElement>('button')]
		.find((one) => one.textContent?.trim() === 'Delete 1 copy')
		?.click();
	await Promise.resolve();
	flushSync();

	expect(shared.releaseMany).toHaveBeenCalledWith([{ asset_id: 'asset-a', location_id: 'here' }]);
});

it('names each group so a still on the board can point at it', () => {
	draw((one) => {
		one.redundancies = [asset()];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	expect(host.querySelector('.group')?.id).toBe('copy-asset-a');
	expect(store.copyKeeperOf(asset())).toBe('here');
});

it('asks for the still by the address that names it, so a second visit asks nothing', () => {
	const shown = draw((one) => {
		one.redundancies = [asset({ art: 'tok1' })];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	expect(shown.querySelector('img')?.getAttribute('src')).toBe('/api/assets/asset-a/thumb?v=tok1');
});

it('leaves the ground where a still cannot be drawn, and groups a long count', () => {
	const shown = draw((one) => {
		one.redundancies = [asset({ art: 'tok1' })];
		one.totalRedundant = 1390;
		one.loaded = true;
	});

	const picture = shown.querySelector('img') as HTMLImageElement;
	picture.dispatchEvent(new Event('error'));
	expect(picture.getAttribute('src')).not.toContain('/thumb');
	expect(shown.textContent).toContain('1,390 file');
});

it('draws where each copy is as the server says it, never the path inside the library', () => {
	const hidden: Copy = { ...copy('here', 2000), rel_path: 'Secret/here.mp4', path: null };
	draw((one) => {
		one.redundancies = [asset({ copies: [hidden, copy('there', 1000)] })];
		one.totalRedundant = 1;
		one.loaded = true;
	});

	const where = [...host.querySelectorAll('.where')].map((one) => one.textContent ?? '');
	expect(where).toEqual(['here.mp4', 'Videos/there.mp4']);
	expect(host.textContent).not.toContain('Secret');
});

it("puts a copy's presses at the foot of its tile, with its name free to wrap between words", async () => {
	draw((one) => {
		one.redundancies = [asset()];
		one.totalRedundant = 1;
		one.loaded = true;
	});
	expect(host.querySelector('.file .name wbr')).not.toBeNull();
	const acts = host.querySelector('.file .acts') as HTMLElement;
	applyStyles(copiesPanelSource, acts);
	expect(getComputedStyle(acts).marginBlockStart).toBe('auto');
	const kept = host.querySelector('.file .kept') as HTMLElement;
	expect(getComputedStyle(kept).getPropertyValue('min-block-size')).toBe('var(--control-height)');
	removeStyles();
});

const gone = 'Videos/there.mp4';

it.each([
	{
		copies: 2,
		said: `Deleted ${gone} from your disk. You still have the copy at Videos/here.mp4.`
	},
	{ copies: 3, said: `Deleted ${gone} from your disk. here.mp4 still has 2 other copies.` }
])('says which copy went and what is kept, of $copies', async ({ copies, said }) => {
	toasts.clear();
	draw((one) => {
		one.loaded = true;
		one.totalRedundant = 1;
		one.redundancies = [
			asset({
				copies: [copy('here', 2000), copy('there', 1000), copy('third', 1000)].slice(0, copies)
			})
		];
	});
	pressed('Delete this copy');
	const confirm = [...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')];
	confirm.find((one) => one.textContent?.includes('Delete copy'))?.click();
	await vi.waitFor(() => expect(toasts.items).toHaveLength(1));
	expect(toasts.items[0].message).toBe(said);
	expect(toasts.items[0].pieces.find((one) => one.kind === 'asset')?.id).toBe('asset-a');
});

describe('a page whose copies did not all go', () => {
	const pages = [asset(), asset({ asset_id: 'asset-b', copies: [copy('b1', 9), copy('b2', 8)] })];

	async function deletePage(refused: { asset_id: string; location_id: string }[]): Promise<void> {
		toasts.clear();
		draw((one) => {
			one.redundancies = pages;
			one.totalRedundant = 2;
			one.loaded = true;
		});
		shared.releaseMany.mockResolvedValueOnce({
			released: 2 - refused.length,
			refused: refused.length,
			refused_copies: refused
		});
		const button = (words: string) =>
			[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
				one.textContent?.includes(words)
			);
		button('Delete the 2 extra copies')?.click();
		flushSync();
		button('Delete 2 copies')?.click();
		await vi.waitFor(() => expect(host.querySelector('[role="alert"]')).not.toBeNull());
	}
	const alert = () =>
		host.querySelector('[role="alert"]')?.textContent?.replace(/\s+/g, ' ').trim();

	it('names the one copy still there by its path, and says how many went', async () => {
		await deletePage([{ asset_id: 'asset-b', location_id: 'b2' }]);
		expect(alert()).toBe("Sift couldn't delete Videos/b2.mp4.");
		expect(host.querySelector('[role="alert"] a')?.getAttribute('href')).toBe('/asset/asset-b');
		expect(toasts.items.map((one) => one.message)).toEqual(['1 copy deleted']);
	});

	it('counts several, and opens onto each of them', async () => {
		await deletePage([
			{ asset_id: 'asset-a', location_id: 'there' },
			{ asset_id: 'asset-b', location_id: 'b2' }
		]);
		expect(alert()).toBe("2 copies couldn't be deleted. Show which");
		expect(toasts.items).toEqual([]);
		const which = host.querySelector<HTMLButtonElement>('[role="alert"] button');
		expect(which?.getAttribute('aria-expanded')).toBe('false');
		which?.click();
		flushSync();
		expect(which?.getAttribute('aria-expanded')).toBe('true');
		expect([...host.querySelectorAll('.stayed a')].map((one) => one.textContent?.trim())).toEqual([
			'Videos/there.mp4',
			'Videos/b2.mp4'
		]);
	});
});
