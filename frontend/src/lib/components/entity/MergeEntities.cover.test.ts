/* Merging from a page's own button, merging songs, and how each thing that moves is said. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';

import type { Weighed } from '$lib/entity/merge.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), weigh: vi.fn(), merge: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));
vi.mock('$lib/entity/merge.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/merge.svelte')>()),
	weighSeveral: mocks.weigh,
	mergeSeveral: mocks.merge
}));

import MergeEntities from './MergeEntities.svelte';
import { ApiError } from '$lib/api/client';

type Props = ComponentProps<typeof MergeEntities>;

function weighed(over: Partial<Weighed> = {}): Weighed {
	return {
		from_name: 'Bryn Calloway',
		into_name: 'Nadia Vance',
		files: 0,
		usernames: 0,
		aliases: 0,
		links: 0,
		faces: 0,
		children: 0,
		facts: 0,
		usernames_named: [],
		aliases_named: [],
		links_named: [],
		faces_from: [],
		children_named: [],
		filled: [],
		job_id: null,
		hidden_by: null,
		name_held: false,
		...over
	};
}

/** Every row the server holds, by id, whatever wall it is read from. */
const ROWS: Record<string, { id: string; name: string; files: number }> = {
	p1: { id: 'p1', name: 'Bryn Calloway', files: 2 },
	p2: { id: 'p2', name: 'Nadia Vance', files: 9 },
	p3: { id: 'p3', name: 'Esme Wrenfield', files: 1 }
};
const served = (one: { id: string; name: string; files: number }) => ({
	id: one.id,
	name: one.name,
	asset_count: one.files,
	item_count: one.files
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
const onmerged = vi.fn();

beforeEach(() => {
	mocks.get.mockImplementation(async (path: string) => {
		const [, , id] = path.split('/');
		if (id) return served(ROWS[id]);
		return { items: Object.values(ROWS).map(served), total: 3 };
	});
	mocks.weigh.mockResolvedValue(weighed({ files: 2 }));
	mocks.merge.mockResolvedValue(weighed({ files: 2 }));
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw(over: Partial<Props>): Promise<void> {
	drawn = mount(MergeEntities, { target: host, props: { onmerged, ...over } });
	await settle();
}

const sheet = () => document.querySelector<HTMLElement>('.merge-sheet');
const text = () => sheet()?.textContent?.replace(/\s+/g, ' ') ?? '';
const lines = () =>
	[...document.querySelectorAll('.merge-sheet li')].map((one) => {
		const line = one.cloneNode(true) as HTMLElement;
		line.querySelector('.moving')?.remove();
		return line.textContent?.replace(/\s+/g, ' ').trim();
	});
const act = () =>
	[...document.querySelectorAll<HTMLButtonElement>('.merge-sheet .buttons button')].at(-1);

/** What the sheet says would happen, with these figures, when two or three people become one. */
async function saysOf(figures: Partial<Weighed>, ids: string[] = ['p1', 'p2']): Promise<unknown[]> {
	mocks.weigh.mockResolvedValue(weighed(figures));
	await draw({ ids, withButton: false, open: true });
	await vi.waitFor(() => {
		flushSync();
		expect(lines().length).toBeGreaterThan(0);
	});
	return lines();
}

/** Press the page's own button, then the person to keep. */
async function chooseFromPage(): Promise<void> {
	await draw({ people: [{ id: 'p1', name: 'Bryn Calloway' }] });
	host.querySelector<HTMLButtonElement>('.merge button')?.click();
	const card = await vi.waitFor(() => {
		flushSync();
		const found = [...document.querySelectorAll<HTMLElement>('.merge-sheet button')].find((one) =>
			one.textContent?.includes('Nadia Vance')
		);
		expect(found).toBeDefined();
		return found!;
	});
	card.click();
	await settle();
}

it("opens from the page's own button on that one, and merges into whoever is chosen", async () => {
	await draw({ people: [{ id: 'p1', name: 'Bryn Calloway' }] });
	expect(sheet()).toBeNull();
	unmount(drawn!);

	await chooseFromPage();
	expect(text()).toContain('Bryn Calloway into another person');
	expect(mocks.weigh).toHaveBeenCalledExactlyOnceWith('person', ['p1'], 'p2');
	await vi.waitFor(() => {
		flushSync();
		expect(act()?.disabled).toBe(false);
	});
	act()?.click();
	await settle();
	expect(mocks.merge).toHaveBeenCalledExactlyOnceWith('person', ['p1'], 'p2');
	expect(onmerged).toHaveBeenCalledExactlyOnceWith('p2');
});

it('opens nothing from the button where there is nobody to merge', async () => {
	await draw({ people: [] });
	host.querySelector<HTMLButtonElement>('.merge button')?.click();
	await settle();
	expect(sheet()).toBeNull();
	expect(mocks.get).not.toHaveBeenCalled();
});

it('says why on the sheet when the count is refused, offers no merge, and leaves it by the button', async () => {
	mocks.weigh.mockRejectedValue(new ApiError(409, 'refused', 'One of them is hidden.'));
	await chooseFromPage();

	await vi.waitFor(() => {
		flushSync();
		expect(sheet()?.querySelector('[role="alert"]')?.textContent).toContain(
			'One of them is hidden.'
		);
	});
	expect(act()?.disabled).toBe(true);
	expect(lines()).toEqual([]);
	expect(host.querySelector('.merge [role="alert"]')).toBeNull();

	sheet()?.querySelector<HTMLButtonElement>('.cancel')?.click();
	await vi.waitFor(() => {
		flushSync();
		expect(host.querySelector('.merge [role="alert"]')?.textContent).toContain(
			'One of them is hidden.'
		);
	});
});

it('says one alias and one link by name, and what is missing by its count alone', async () => {
	const said = await saysOf({
		aliases: 1,
		aliases_named: [{ name: 'quillmoss', where: null, whose: 'Bryn Calloway' }],
		links: 1,
		links_named: [{ name: 'example.com/bryn', where: null, whose: 'Bryn Calloway' }],
		facts: 1
	});
	expect(said.slice(0, 3)).toEqual([
		'Alias quillmoss moves to Nadia Vance',
		'Link example.com/bryn moves too',
		'1 field Nadia Vance is missing is filled in from Bryn Calloway'
	]);
});

it('says several faces with whose each was, and several fields from several people', async () => {
	const said = await saysOf(
		{
			faces: 5,
			faces_from: [
				{ whose: 'Bryn Calloway', count: 3 },
				{ whose: 'Esme Wrenfield', count: 2 }
			],
			facts: 2
		},
		['p1', 'p2', 'p3']
	);
	expect(said.slice(0, 2)).toEqual([
		'5 confirmed faces move too: 3 from Bryn Calloway, 2 from Esme Wrenfield',
		'2 fields Nadia Vance is missing are filled in from the other 2'
	]);
	expect(said).toContain('The other 2 are then removed, and the names stay searchable');
});

it('says a Site published under one that goes is moved, not removed', async () => {
	mocks.weigh.mockResolvedValue(
		weighed({
			children: 1,
			children_named: [{ name: 'marram', where: null, whose: 'Bryn Calloway' }]
		})
	);
	await draw({ ids: ['p1', 'p2'], kind: 'site', withButton: false, open: true });
	await vi.waitFor(() => {
		flushSync();
		expect(lines()).toContain(
			"marram, published under Bryn Calloway, is published under Nadia Vance instead, and isn't removed"
		);
	});
});

it('lists the files that move, except of a Site whose listing holds more than moves', async () => {
	const offered = () => sheet()?.querySelector('.moving button')?.textContent?.trim();
	await saysOf({ files: 2 });
	expect(offered()).toBe('Show each');
	unmount(drawn!);

	mocks.weigh.mockResolvedValue(weighed({ files: 2, children: 1 }));
	await draw({ ids: ['p1', 'p2'], kind: 'site', withButton: false, open: true });
	await vi.waitFor(() => {
		flushSync();
		expect(lines()[0]).toBe('2 files move to Nadia Vance');
	});
	expect(offered()).toBeUndefined();
});

it('merges songs by their files alone, promising nothing about names', async () => {
	await draw({ ids: ['p1', 'p2'], kind: 'song', withButton: false, open: true });
	await vi.waitFor(() => {
		flushSync();
		expect(lines()).toEqual([
			'2 files move to Nadia Vance',
			'Bryn Calloway is then removed',
			'No file is deleted',
			"This merge can't be undone"
		]);
	});
	expect(text()).toContain('Merge 2 songs');
	expect(text()).toContain('9 files');
	expect(mocks.get.mock.calls.map(([path]) => path)).toEqual(['/songs/p1', '/songs/p2']);
	expect(mocks.weigh).toHaveBeenCalledExactlyOnceWith('song', ['p1'], 'p2');
});
