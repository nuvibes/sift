/*
 * One tab's wall on an entity page past its first page: turning it, searching it, reading it again,
 * and what a card's menu does to the thing it draws.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	createRawSnippet,
	flushSync,
	mount,
	unmount,
	type Component,
	type ComponentProps
} from 'svelte';

const server = vi.hoisted(() => ({
	answers: {} as Record<string, unknown>,
	reads: [] as { path: string; query?: Record<string, unknown> }[]
}));

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			server.reads.push({ path, query: options?.query });
			if (path in server.answers) return server.answers[path];
			if (path === '/loops')
				return {
					items: [{ id: 'm1', media_type: 'video', width: 1920, height: 1080, duration_ms: 4000 }],
					total: 1,
					offset: 0,
					limit: 48,
					complete: true
				};
			if (path === '/sharing/groups/on') return { groups: [] };
			if (path.startsWith('/sharing')) return [];
			return {};
		}),
		post: vi.fn(async () => ({ changed: 1, skipped: 0, reason: null })),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => undefined)
	}
}));
vi.mock('$lib/entity/related.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/entity/related.svelte')>()),
	loadRelated: vi.fn()
}));

import RelatedWall from './RelatedWall.svelte';
import { goto } from '$app/navigation';
import { page } from '$app/state';
import { ApiError, api } from '$lib/api/client';
import { loadRelated, type RelatedRow } from '$lib/entity/related.svelte';
import { forgetMeasurements } from '$lib/grid/cards.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

vi.setConfig({ testTimeout: 20_000 });

type Props = ComponentProps<typeof RelatedWall>;

const load = vi.mocked(loadRelated);
const address = page as unknown as { url: URL };
/** Everything the tab lists, a page of it answered at a time. */
let every: RelatedRow[] = [];
/** The most cards one answer draws, so a long list costs a test only its first few. */
let drawnOf = Infinity;
let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const many = (count: number): RelatedRow[] =>
	Array.from({ length: count }, (_unused, at) => ({ id: `t${at}`, name: `tag ${at}` }));

beforeEach(() => {
	forgetMeasurements();
	server.answers = {};
	server.reads = [];
	every = [];
	drawnOf = Infinity;
	vi.clearAllMocks();
	load.mockImplementation(async (_on, _id, showing, { limit = 60, offset = 0 } = {}) => {
		if (showing === 'loops') throw new Error('the media grid reads these');
		return { items: every.slice(offset, offset + Math.min(limit, drawnOf)), total: every.length };
	});
	session.viewer = { role: 'admin' } as Viewer;
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (mounted) void unmount(mounted, { outro: false });
	mounted = null;
	document.body.innerHTML = '';
	address.url = new URL('http://localhost/');
	session.viewer = undefined;
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

function draw(showing: Props['showing'], extra: Partial<Props> = {}) {
	const props = reactiveProps<Props>({
		on: 'person',
		id: 'p1',
		showing,
		title: 'Tags',
		icon: 'shoppingmode',
		...extra
	});
	mounted = mount(RelatedWall as Component<Props>, { target: host, props });
	flushSync();
	return props;
}

const words = (node: Element | null | undefined) =>
	(node?.textContent ?? '')
		.replace(/[\uE000-\uF8FF]/g, '')
		.replace(/\s+/g, ' ')
		.trim();
const cards = () => [...host.querySelectorAll('.card')];
const card = (name: string) => cards().find((one) => words(one).includes(name))!;
const labelled = (label: string) =>
	host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
const rows = () => [
	...([...document.querySelectorAll('[role="menu"]')]
		.at(-1)
		?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])
];
const row = (label: string) => rows().find((one) => words(one) === label);

async function menuOn(name: string) {
	card(name).dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 5, clientY: 5 })
	);
	await eventually(() => expect(rows().length).toBeGreaterThan(0));
}

function pick(name: string) {
	card(name)
		.querySelector('.face')!
		.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	flushSync();
}

/** Type in the tab's own box and press Enter. */
function search(typed: string) {
	const box = host.querySelector<HTMLInputElement>('input[placeholder^="Search"]')!;
	box.value = typed;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
}

const markup = (html: string) => createRawSnippet(() => ({ render: () => html }));

describe('turning the page', () => {
	it('goes on, back, to the end and to a place typed', async () => {
		every = many(200);
		drawnOf = 2;
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(2));
		const turn = async (label: string, first: string) => {
			labelled(label).click();
			await eventually(() => expect(words(cards()[0])).toContain(first));
		};

		await turn('Next page', 'tag 60');
		await turn('Next page', 'tag 120');
		await turn('Previous page', 'tag 60');
		await turn('Go to the last page', 'tag 180');
		await turn('Go to the first page', 'tag 0');

		labelled('Go to a position').click();
		flushSync();
		const box = host.querySelector<HTMLInputElement>('.jump input')!;
		box.value = '100';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await eventually(() => expect(words(cards()[0])).toContain('tag 99'));
	});

	it('waits while another tab is on its way', async () => {
		every = many(200);
		drawnOf = 2;
		const props = draw('tags');
		await eventually(() => expect(cards()).toHaveLength(2));
		load.mockReturnValue(new Promise(() => {}));
		props.showing = 'collections';
		flushSync();
		const asked = load.mock.calls.length;

		labelled('Next page').click();
		flushSync();

		expect(load.mock.calls.length).toBe(asked);
		expect(words(cards()[0])).toContain('tag 0');
	});
});

describe('the box over the cards', () => {
	it('puts the words typed in the address once Enter is pressed', async () => {
		every = many(3);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(3));
		search('dunes');

		expect(goto).toHaveBeenCalledWith('/?called=dunes', { replace: true, reset: false });
	});

	it("counts the bar's filters within the words asked", async () => {
		address.url = new URL('http://localhost/?called=dunes');
		draw('tags');
		await eventually(() =>
			expect(load).toHaveBeenLastCalledWith(
				'person',
				'p1',
				'tags',
				expect.objectContaining({ words: 'dunes' })
			)
		);

		const within = screenBar.tools.narrowing!.within!();
		expect([within.get('prefix'), within.get('anywhere')]).toEqual(['dunes', 'true']);
	});
});

describe('a list that cannot be read', () => {
	it('says so in place of the cards', async () => {
		load.mockRejectedValue(new Error('down'));
		draw('tags');

		await eventually(() => expect(words(host)).toContain("This list couldn't be loaded."));
		expect(cards()).toHaveLength(0);
	});

	describe('and why', () => {
		const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
		const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
		const fault = () =>
			new ApiError(500, SAID, undefined, undefined, false, false, undefined, REFERENCE);
		const line = async (role: Viewer['role'], why: Error) => {
			session.viewer = { id: 'u1', role } as Viewer;
			load.mockRejectedValue(why);
			draw('tags');
			await eventually(() => expect(host.querySelector('p.problem')).not.toBeNull());
			return host.querySelector('p.problem')!;
		};

		it('gives an admin the reference of a fault in Sift, and its line in the log', async () => {
			const said = await line('admin', fault());
			expect(words(said)).toBe(`${SAID} Open the log`);
			expect(said.querySelector('a')?.getAttribute('href')).toContain(`find=${REFERENCE}`);
		});

		it('gives a guest the reference alone', async () => {
			const said = await line('guest', fault());
			expect(words(said)).toBe(SAID);
			expect(said.querySelector('a')).toBeNull();
		});

		it('keeps its own sentence for any other failure', async () => {
			const said = await line('admin', new ApiError(503, 'Busy.'));
			expect(words(said)).toBe("This list couldn't be loaded.");
			expect(said.querySelector('a')).toBeNull();
		});
	});

	it('keeps the cards when only a re-read fails', async () => {
		every = many(2);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(2));
		load.mockRejectedValue(new Error('down'));
		const before = load.mock.calls.length;
		libraryChanges.changed();
		await eventually(() => expect(load.mock.calls.length).toBeGreaterThan(before));
		await Promise.allSettled(load.mock.results.map((one) => one.value));
		flushSync();

		expect(cards()).toHaveLength(2);
		expect(words(host)).not.toContain("This list couldn't be loaded.");
	});

	it('says nothing of a tab already left', async () => {
		let refuse: (error: Error) => void = () => {};
		load.mockReturnValueOnce(new Promise((_resolve, reject) => (refuse = reject)));
		const props = draw('collections');
		every = many(2);
		props.showing = 'tags';
		await eventually(() => expect(cards()).toHaveLength(2));

		refuse(new Error('down'));
		await Promise.allSettled(load.mock.results.map((one) => one.value));
		flushSync();

		expect(cards()).toHaveLength(2);
		expect(words(host)).not.toContain("This list couldn't be loaded.");
	});
});

describe("a card's menu", () => {
	const pinned = () => vi.mocked(api.put).mock.calls.map(([path]) => path);

	it('pins it and reads the wall again without clearing it', async () => {
		every = many(3);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(3));
		const before = load.mock.calls.length;
		await menuOn('tag 1');
		row('Pin')!.click();

		await eventually(() => expect(load.mock.calls.length).toBeGreaterThan(before));
		expect(cards()).toHaveLength(3);
		expect(pinned()).toEqual(['/tags/t1/pin']);
	});

	it('acts on everything picked, in the order drawn, and lets the picks go', async () => {
		every = many(3);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(3));
		pick('tag 2');
		pick('tag 0');
		expect(words(host)).toContain('2 tags selected');
		await menuOn('tag 2');
		row('Pin')!.click();

		await eventually(() => expect(host.querySelectorAll('.card.selected')).toHaveLength(0));
		expect(pinned()).toEqual(['/tags/t0/pin', '/tags/t2/pin']);
	});

	it('renames the card it was opened on, whatever else is picked', async () => {
		every = many(3);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(3));
		pick('tag 0');
		pick('tag 2');
		await menuOn('tag 2');
		row('Rename')!.click();

		await eventually(() =>
			expect(document.querySelector<HTMLInputElement>('[role="alertdialog"] input')?.value).toBe(
				'tag 2'
			)
		);
	});

	it('offers the way back for a person known to be kept local and out of swaps', async () => {
		every = [{ id: 'p2', name: 'Nadia Vance' }];
		server.answers['/swap/keep-out/person/p2'] = { id: 'p2', kept_out_here: true, by: [] };
		server.answers['/stash-boxes/enrichment/person/p2'] = {
			kept_local: true,
			refused: true,
			why: 'Kept local by you.'
		};
		draw('people');
		await eventually(() => expect(cards()).toHaveLength(1));
		// The first opening asks where the person stands; the next one knows.
		await menuOn('Nadia Vance');
		await eventually(() =>
			expect(server.reads.map((one) => one.path)).toEqual(
				expect.arrayContaining(Object.keys(server.answers))
			)
		);
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await eventually(() => expect(rows()).toHaveLength(0));
		await menuOn('Nadia Vance');

		expect(row('Allow swapping'), rows().map(words).join(' / ')).toBeDefined();
		expect(row('Allow enrichment')).toBeDefined();
		expect(row(['Enrich', 'Kept local by you.'].join(' '))?.getAttribute('aria-disabled')).toBe(
			'true'
		);
	});

	it('leaves the enrichment rows out for a collection, which no box knows', async () => {
		every = [{ id: 'c1', name: 'Harbour' }];
		draw('collections');
		await eventually(() => expect(cards()).toHaveLength(1));
		await menuOn('Harbour');

		expect(row('Rename')).toBeDefined();
		expect(row("Don't enrich")).toBeUndefined();
		expect(row("Don't swap")).toBeUndefined();
	});

	it('merges the Sites picked, both of them on the sheet', async () => {
		every = [
			{ id: 's1', name: 'Northlight Media' },
			{ id: 's2', name: 'Pier Nine Media' }
		];
		for (const one of every) server.answers[`/sites/${one.id}`] = { ...one, asset_count: 3 };
		// Counting what would move is the sheet's own business, tested with it.
		vi.mocked(api.post).mockReturnValueOnce(new Promise(() => {}));
		draw('sites', { title: 'Sites' });
		await eventually(() => expect(cards()).toHaveLength(2));
		pick('Northlight Media');
		pick('Pier Nine Media');
		await menuOn('Pier Nine Media');
		row('Merge')!.click();

		await eventually(() =>
			expect(
				[...document.querySelectorAll('.decide [role="radio"]')].map(
					(one) => one.getAttribute('aria-label') ?? words(one)
				)
			).toEqual([
				expect.stringContaining('Northlight Media'),
				expect.stringContaining('Pier Nine Media')
			])
		);
	});
});

describe("a card's sharing mark", () => {
	it('opens sharing on that thing', async () => {
		every = [{ id: 't7', name: 'dunes', shared: true, shared_here: true }];
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(1));
		host.querySelector<HTMLButtonElement>('button[aria-label$="Open sharing"]')!.click();

		await eventually(() =>
			expect(words(document.querySelector('[role="dialog"]'))).toContain('dunes')
		);
	});
});

describe('a finger held on a card', () => {
	it('picks it without opening it, and a finger lifted early does not', async () => {
		every = many(2);
		draw('tags');
		await eventually(() => expect(cards()).toHaveLength(2));
		vi.useFakeTimers();
		try {
			const touch = (name: string, type: string) =>
				card(name)
					.querySelector('.face')!
					.dispatchEvent(
						new PointerEvent(type, { bubbles: true, pointerType: 'touch', isPrimary: true })
					);
			touch('tag 0', 'pointerdown');
			touch('tag 0', 'pointerup');
			vi.advanceTimersByTime(2_000);
			flushSync();
			expect(words(host)).not.toContain('selected');

			touch('tag 1', 'pointerdown');
			vi.advanceTimersByTime(2_000);
			flushSync();
			expect(words(host)).toContain('1 tag selected');
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('the Loops tab', () => {
	it.each([
		['', false],
		['?called=slow', true]
	])('reports how many it found at "%s"', async (query, searched) => {
		address.url = new URL(`http://localhost/${query}`);
		const oncount = vi.fn();
		draw('loops', { title: 'Loops', oncount });

		await eventually(() => expect(oncount).toHaveBeenLastCalledWith(1, searched));
		const asked = server.reads.filter((one) => one.path === '/loops');
		expect(asked.at(-1)!.query!.called).toBe(searched ? 'slow' : undefined);
	});

	it('searches from its own box', async () => {
		draw('loops', { title: 'Loops' });
		search('slow');

		expect(goto).toHaveBeenCalledWith('/?called=slow', { replace: true, reset: false });
	});
});

describe('what a page adds to the wall', () => {
	it('draws its own line under each card, told which card and what kind', async () => {
		every = many(2);
		draw('tags', {
			under: createRawSnippet<[RelatedRow, string]>((one, kind) => ({
				render: () => `<p class="own">${kind()}: ${one().name}</p>`
			})) as Props['under']
		});

		await eventually(() =>
			expect([...host.querySelectorAll('.card .own')].map(words)).toEqual([
				'tags: tag 0',
				'tags: tag 1'
			])
		);
	});

	it("draws the page's own cards after the last page only", async () => {
		every = many(70);
		draw('tags', { trailing: 1, after: markup('<p class="tail">Unclaimed</p>') });
		await eventually(() => expect(cards()).toHaveLength(60));
		expect(host.querySelector('.tail')).toBeNull();

		labelled('Go to the last page').click();
		await eventually(() => expect(host.querySelector('.tail')).not.toBeNull());
	});
});

describe('a song', () => {
	it('names who the song credits', async () => {
		every = [
			{ id: 'g1', name: 'Slow tide', artists: [{ id: 'r1', name: 'Orla Tennant' }] } as RelatedRow
		];
		draw('songs', { title: 'Music' });

		await eventually(() => expect(words(card('Slow tide'))).toContain('Orla Tennant'));
	});
});
