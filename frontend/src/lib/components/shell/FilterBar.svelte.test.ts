import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import codepoints from '$lib/generated/icon-codepoints.json';

const held = vi.hoisted(() => ({
	url: new URL('http://x/browse'),
	gone: [] as string[],
	moved: () => {}
}));

vi.mock('$app/state', async () => {
	const { createSubscriber } = await import('svelte/reactivity');
	const follow = createSubscriber((moved) => {
		held.moved = moved;
	});
	return {
		get page() {
			follow();
			return { url: held.url };
		}
	};
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn((where: URL | string) => {
		held.gone.push(String(where));
		return Promise.resolve();
	})
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path === '/assets/facets/columns') {
				const columns = [options?.query?.facet ?? ''].flat().map(String);
				return {
					columns: columns.map((facet) => ({ facet, values: [{ value: 'runway', count: 3 }] }))
				};
			}
			if (path.endsWith('/facets')) {
				const facet = String(options?.query?.facet ?? '');
				const word =
					path === '/assets/facets'
						? 'runway'
						: facet === 'hair_color'
							? 'BLONDE'
							: `only-${facet}`;
				return { facet, values: [{ value: word, count: 3 }] };
			}
			if (/^\/(sites|tags)\/[0-9A-Z]{26}$/.test(path)) return { name: 'Harbour Network' };
			return { items: [], text: '', clauses: [], terms: {}, problems: [] };
		}),
		post: vi.fn(async () => ({})),
		patch: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const FilterBar = (await import('./FilterBar.svelte')).default;
const { goto } = await import('$app/navigation');
const { api } = await import('$lib/api/client');
const { screenBar, FILTERS_PANEL, PHONE_SHEET } = await import('./screen-bar.svelte');
const { stage } = await import('./stage.svelte');
const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const { savedSearches } = await import('$lib/search/saved-searches.svelte');

let host: HTMLElement | undefined;
let drawn: Record<string, unknown> | undefined;
const owner = Symbol('a screen');

function draw(at = '') {
	held.url = new URL(`http://x/browse${at}`);
	held.gone.length = 0;
	screenBar.publish(owner, { filterable: true });
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();
}

function drawOverPeople(at = '') {
	held.url = new URL(`http://x/people${at}`);
	held.gone.length = 0;
	screenBar.publish(owner, { filterable: true, subject: 'person' });
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();
}

function drawOverACardTab(at = '') {
	held.url = new URL(`http://x/people/p1${at}`);
	held.gone.length = 0;
	screenBar.publish(owner, { filterable: 'This wall is seen with, not files' });
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();
}

function go(at: string) {
	held.url = new URL(`http://x/browse${at}`);
	held.moved();
	flushSync();
}

const barChips = () => chipsIn('.bar');

function chipsIn(where: string): string[] {
	return [...(host?.querySelectorAll(`${where} .filters .chip`) ?? [])].map((one) =>
		(one.textContent ?? '')
			.replace(/[^\x20-\x7E]/g, '')
			.replace(/\s+/g, ' ')
			.trim()
	);
}

async function openPanel() {
	screenBar.show(FILTERS_PANEL);
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

function columnRow(word: string): HTMLElement | undefined {
	return [...(host?.querySelectorAll<HTMLElement>('.column .value') ?? [])].find((one) =>
		one.textContent?.includes(word)
	);
}

beforeEach(() => {
	localStorage.setItem('sift.filters.bar.pinned', 'yes');
	savedSearches.items = [
		{ id: 'kept', name: 'Runway clips', query: 'tags=runway&people=Anna', kind: 'asset' },
		{ id: 'other', name: 'PMV', query: 'tags=PMV', kind: 'asset' },
		{ id: 'theirs', name: 'Redheads', query: 'hair_color=RED', kind: 'person' }
	];
	savedSearches.loaded = true;
	savedSearches.editing = null;
	vi.mocked(api.get).mockClear();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	host = undefined;
	screenBar.release(owner);
	screenBar.close();
	savedSearches.items = [];
	savedSearches.loaded = false;
	savedSearches.editing = null;
	localStorage.clear();
});

describe('what the row says', () => {
	it('draws a chip for every named filter in the address', () => {
		draw('?tags=beach&media=video');

		expect(barChips()).toEqual(['tags: beach', 'media: Videos']);
	});

	it('draws no row at all when nothing is narrowing the screen', () => {
		draw();

		expect(host?.querySelector('.bar')?.className).toContain('nothing');
	});

	it('draws the row for the menus only while the window is filled', () => {
		draw();
		expect(
			host?.querySelector('.bar [aria-label="Filter"]'),
			'the menus left the top bar'
		).toBeNull();
		if (drawn) unmount(drawn);
		host?.remove();
		stage.filling = true;
		try {
			draw();
			const bar = host?.querySelector('.bar');
			expect(bar?.className).not.toContain('nothing');
			expect(bar?.querySelector('[aria-label="Filter"]')).not.toBeNull();
		} finally {
			stage.filling = false;
		}
	});

	it('names the screen after a kept filter when it is exactly one of them', () => {
		draw('?people=Anna&tags=runway');

		expect(barChips()[0]).toContain('Runway clips');
	});

	it('stops naming it the moment one of its filters changes', () => {
		draw('?people=Anna&tags=runway&rating=8');

		expect(barChips().some((one) => one.includes('Runway clips'))).toBe(false);
	});
});

describe('the bar while it is not pinned', () => {
	beforeEach(() => localStorage.removeItem('sift.filters.bar.pinned'));

	const named = (name: string) =>
		host?.querySelector<HTMLButtonElement>(`:is(.bar, .picks) [aria-label="${name}"]`) ?? null;
	const folded = () => host?.querySelector('.bar-fold')?.classList.contains('folded');
	const shut = () => {
		screenBar.close();
		flushSync();
	};

	it('draws no chips, and the Filter control is told how many filters are on', () => {
		draw('?tags=beach&media=video|gif');

		expect([barChips(), folded()]).toEqual([[], true]);
		expect(screenBar.filtersOn).toEqual({ count: 3, saved: null });
	});

	it('tells the control nothing is on where nothing is, and once the bar has gone', () => {
		draw();
		expect(screenBar.filtersOn).toBeNull();
		unmount(drawn!);
		host?.remove();

		draw('?tags=beach');
		expect(screenBar.filtersOn).not.toBeNull();
		unmount(drawn!);
		drawn = undefined;
		flushSync();
		expect(screenBar.filtersOn).toBeNull();
	});

	it('draws the chips and everything that acts on them while the panel is open', async () => {
		draw('?tags=beach&username=ac1');
		await openPanel();

		expect(chipsIn('.picks')).toEqual(['username: a username', 'tags: beach']);
		expect(named('Add to saved filters')).not.toBeNull();
		const clear = [...(host?.querySelectorAll<HTMLElement>('.picks button') ?? [])].find(
			(one) => one.textContent?.trim() === 'Clear all'
		);
		clear?.click();
		flushSync();
		expect(held.gone).toEqual(['/browse?']);

		shut();
		expect([barChips(), folded()]).toEqual([[], true]);
	});

	it('stays once it is pinned, on the next visit too, until it is unpinned', async () => {
		draw('?tags=beach');
		await openPanel();
		const pin = named('Pin the filters bar')!;
		expect(pin.getAttribute('aria-pressed')).toBe('false');
		expect(
			[...pin.closest('.keeping')!.querySelectorAll('button')].map((one) =>
				one.getAttribute('aria-label')
			)
		).toEqual(['Pin the filters bar', 'Add to saved filters']);
		pin.click();
		flushSync();
		shut();
		expect(barChips()).toEqual(['tags: beach']);
		unmount(drawn!);
		host?.remove();

		draw('?tags=beach');
		expect(barChips()).toEqual(['tags: beach']);
		const off = named('Unpin the filters bar')!;
		expect(off.getAttribute('aria-pressed')).toBe('true');
		off.click();
		flushSync();
		expect([barChips(), folded()]).toEqual([[], true]);
	});

	it('goes on drawing them where the panel that would bring them back cannot open', () => {
		drawOverACardTab('?tags=beach');

		expect(barChips()).toEqual(['tags: beach']);
		expect(named('Pin the filters bar'), 'a pin that would do nothing').toBeNull();
	});

	it('always draws them on a phone, on one line with Clear all beside it', () => {
		localStorage.removeItem('sift.filters.bar.pinned');
		phoneWidth.yes = true;
		try {
			draw('?tags=beach&media=video');
			expect(barChips()).toEqual(['tags: beach', 'media: Videos']);
			expect(named('Pin the filters bar'), 'a pin with nothing to choose').toBeNull();
			const clear = [...host!.querySelectorAll<HTMLElement>('.tools button')].find(
				(one) => one.textContent?.trim() === 'Clear all'
			);
			clear!.click();
			expect(held.gone).toEqual(['/browse?']);
		} finally {
			phoneWidth.yes = false;
		}
	});

	it('draws no row on a phone where nothing filters', () => {
		localStorage.removeItem('sift.filters.bar.pinned');
		phoneWidth.yes = true;
		try {
			draw();
			expect([barChips(), folded()]).toEqual([[], true]);
		} finally {
			phoneWidth.yes = false;
		}
	});
});

describe('the saved filter in force', () => {
	const lit = () =>
		[...(host?.querySelectorAll('.kept.applied .name') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);

	it('is named to the Filter control and lit in the list, until a filter changes', async () => {
		draw('?people=Anna&tags=runway');
		expect(screenBar.filtersOn).toEqual({ count: 2, saved: 'Runway clips' });
		await openPanel();
		expect(lit()).toEqual(['Runway clips']);
		unmount(drawn!);
		host?.remove();

		draw('?people=Anna&tags=runway&rating=8');
		expect(screenBar.filtersOn).toEqual({ count: 3, saved: null });
		await openPanel();
		expect(lit()).toEqual([]);
	});

	it('is not in force under words it was not saved with', () => {
		draw('?people=Anna&tags=runway&q=dusk');
		expect(screenBar.filtersOn?.saved).toBeNull();
	});

	it('is the one the wall opens with, of two that hold the same filters', async () => {
		savedSearches.items = [
			{ id: 'a', name: 'First kept', query: 'tags=beach', kind: 'asset' },
			{ id: 'b', name: 'Opens here', query: 'tags=beach', kind: 'asset', opens_wall: 'browse' }
		];
		draw('?tags=beach');
		await openPanel();
		expect(lit()).toEqual(['Opens here']);
	});
});

describe('which narrowing a chip writes to', () => {
	it("the row's own cross navigates, because the row describes the SCREEN", () => {
		draw('?tags=beach&media=video');

		host?.querySelector<HTMLElement>('.filters .chip .remove')?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		expect(held.gone[0]).toContain('media=video');
		expect(held.gone[0]).not.toContain('tags=beach');
	});

	it('the row goes on describing the screen while a kept filter is being edited', async () => {
		draw('?tags=beach&media=video');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway&people=Anna',
			kind: 'asset'
		};
		flushSync();

		expect(barChips()).toEqual(['tags: beach', 'media: Videos']);
	});

	it("the row's cross still navigates WHILE an edit is open", async () => {
		draw('?tags=beach&media=video');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway',
			kind: 'asset'
		};
		flushSync();

		host?.querySelector<HTMLElement>('.filters .chip .remove')?.click();
		flushSync();

		expect(held.gone, 'taking a chip off the ROW did not navigate').toHaveLength(1);
		expect(held.gone[0]).toContain('media=video');
		expect(savedSearches.editing?.draft, 'the row wrote the draft instead').toBe('tags=runway');
	});

	it('an edit writes the DRAFT and never the address', async () => {
		draw('?tags=beach');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway&people=Anna',
			kind: 'asset'
		};
		flushSync();

		const editing = host?.querySelector('[aria-label="Editing a saved filter"]');
		expect(editing, 'the edit is not drawn, so nothing below it means anything').not.toBeNull();
		editing?.querySelector<HTMLElement>('.chip .remove')?.click();
		flushSync();

		expect(held.gone, 'the screen was navigated during an edit').toHaveLength(0);
		expect(savedSearches.editing?.draft).toBe('people=Anna');
		expect(barChips()).toEqual(['tags: beach']);
	});

	it('leaves the address alone when an edit is cancelled', async () => {
		draw('?tags=beach');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway',
			kind: 'asset'
		};
		flushSync();

		const cancel = [...(host?.querySelectorAll('button') ?? [])].find((one) =>
			one.textContent?.includes('Cancel')
		);
		cancel?.click();
		flushSync();

		expect(savedSearches.editing).toBeNull();
		expect(held.gone).toHaveLength(0);
		expect(barChips()).toEqual(['tags: beach']);
	});
});

describe('one chip per value', () => {
	function tagsIn(address: string): string[] {
		return new URL(address, 'http://x').searchParams.getAll('tags');
	}

	it('draws each value of one dimension as its own chip', () => {
		draw('?tags=runway|Edited');
		expect(barChips()).toEqual(['tags: runway', 'tags: Edited']);
	});

	it('refuses the one value pressed and keeps the other', () => {
		draw('?tags=runway|Edited');
		host?.querySelectorAll<HTMLElement>('.filters .chip .body')[1]?.click();
		flushSync();
		expect(tagsIn(held.gone[0])).toEqual(['runway', '-Edited']);
	});

	it('refuses a value where its facet stood, ahead of the facets after it', () => {
		draw('?tags=a|b&people=c');
		host?.querySelector<HTMLElement>('.filters .chip .body')?.click();
		flushSync();
		expect([...new URL(held.gone[0], 'http://x').searchParams]).toEqual([
			['tags', 'b'],
			['tags', '-a'],
			['people', 'c']
		]);
		expect(vi.mocked(goto).mock.lastCall?.[1]).toEqual({ reset: false });
	});

	it('says a presence filter whole, and a press swaps Has for No', () => {
		draw('?tags=any');
		expect(barChips()).toEqual(['tags: Has Tags']);
		host?.querySelector<HTMLElement>('.filters .chip .body')?.click();
		flushSync();
		expect(tagsIn(held.gone[0])).toEqual(['none']);
	});

	it('keeps a value refused on its own when any-or-all is switched', () => {
		draw('?tags=runway|Edited&tags=-PMV');
		host?.querySelector<HTMLElement>('.filters .chip .aside button')?.click();
		flushSync();
		expect(tagsIn(held.gone[0])).toEqual(['runway,Edited', '-PMV']);
	});

	it('refuses one value of a kept filter in its editor, and Save would keep the refusal', async () => {
		draw('?tags=beach');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway|Edited',
			kind: 'asset'
		};
		flushSync();

		const editing = host?.querySelector('[aria-label="Editing a saved filter"]');
		expect(editing?.querySelectorAll('.chip')).toHaveLength(2);
		editing?.querySelectorAll<HTMLElement>('.chip .body')[1]?.click();
		flushSync();

		expect(held.gone, 'the screen was navigated during an edit').toHaveLength(0);
		expect(tagsIn(`?${savedSearches.editing?.draft}`)).toEqual(['runway', '-Edited']);
	});
});

describe('the panel the row drops open', () => {
	beforeEach(() => localStorage.removeItem('sift.filters.bar.pinned'));

	it('is drawn once the bar says it is open', async () => {
		draw('?tags=beach');
		await openPanel();

		expect(host?.querySelector('.bar-panel')).not.toBeNull();
	});

	const inPanel = (what: string) => [
		...(host?.querySelectorAll<HTMLElement>(`.bar-panel .picks ${what}`) ?? [])
	];

	it('draws no row for filters while there are none, and no place kept for them', async () => {
		draw();
		await openPanel();

		expect(host?.querySelector('.bar-fold')?.className).toContain('folded');
		expect(host?.querySelector('.bar-panel .picks')).toBeNull();
		expect(host?.textContent).not.toContain('No filters selected');
	});

	it('draws the picks under everything else in it, so the first one moves no column', async () => {
		draw('?tags=runway');
		await openPanel();

		expect(host?.querySelector('.bar-fold')?.className).toContain('folded');
		expect(inPanel('.chip')).toHaveLength(1);
		const picks = host!.querySelector('.bar-panel .picks')!;
		for (const above of ['.columns', '.foot']) {
			const where = host!.querySelector(`.bar-panel ${above}`)!.compareDocumentPosition(picks);
			expect(where & Node.DOCUMENT_POSITION_FOLLOWING, above).toBeTruthy();
		}
	});

	it('leaves the chips of a pinned bar on the bar while it is open', async () => {
		localStorage.setItem('sift.filters.bar.pinned', 'yes');
		draw('?tags=runway');
		expect(barChips()).toEqual(['tags: runway']);
		await openPanel();

		expect(barChips()).toEqual(['tags: runway']);
		expect(inPanel('.chip')).toHaveLength(0);
	});

	it('draws the first pick after Clear all in the panel, with the bar pinned too', async () => {
		localStorage.setItem('sift.filters.bar.pinned', 'yes');
		draw('?tags=runway');
		await openPanel();
		go('');
		expect(host?.querySelector('.bar-fold')?.className).toContain('folded');
		screenBar.release(owner);
		go('?tags=beach');
		screenBar.publish(owner, { filterable: true });
		flushSync();
		await openPanel();

		expect(barChips()).toEqual([]);
		expect(inPanel('.chip')).toHaveLength(1);
	});
});

describe("the phone's sheet", () => {
	afterEach(() => {
		phoneWidth.yes = false;
	});

	async function openSheet(tools: Record<string, unknown>, at = '?tags=beach') {
		phoneWidth.yes = true;
		held.url = new URL(`http://x/browse${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, tools);
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		screenBar.show(PHONE_SHEET);
		flushSync();
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
		return host.querySelector('aside.drawer') as HTMLElement;
	}

	const ORDERS = [
		{ value: 'newest', label: 'Newest first' },
		{ value: 'oldest', label: 'Oldest first' }
	];

	it('steps back to the rows on Back, then closes', async () => {
		hasCloseWatcher();
		const sheet = await openSheet({ filterable: true, sorts: ORDERS, sort: 'newest' });
		sheet.querySelector<HTMLElement>('[data-facet="media"]')!.click();
		flushSync();
		await tick();
		expect(sheet.querySelector('.facet-row')).toBeNull();

		pressBack();
		await tick();
		flushSync();
		expect(sheet.querySelector('[data-facet="media"]'), 'Back left the rows').not.toBeNull();
		expect(sheet.classList.contains('open')).toBe(true);

		await tick();
		pressBack();
		flushSync();
		expect(sheet.classList.contains('open')).toBe(false);
		vi.unstubAllGlobals();
	});

	it('holds the orders and the facets, and a tick in it filters the screen', async () => {
		const sheet = await openSheet({ filterable: true, sorts: ORDERS, sort: 'newest' });

		expect(sheet, 'no sheet').not.toBeNull();
		expect(sheet.classList.contains('open')).toBe(true);
		expect(sheet.getAttribute('aria-label')).toBe('Filter and sort');
		expect(sheet.querySelector('[aria-label="Sort by"]'), 'no orders in it').not.toBeNull();
		const lines = [...sheet.querySelectorAll<HTMLElement>('.facet-row')];
		const line = (label: string) =>
			lines.find((one) => one.querySelector('.name')?.textContent === label)!;
		expect(line('Tags').querySelector('.says')?.textContent?.trim()).toBe('beach');
		expect(line('Media type').querySelector('.says')?.textContent?.trim()).toBe('Any');
		line('Tags').click();
		flushSync();
		for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
		flushSync();
		expect(sheet.querySelector('[aria-label="Sort by"]'), 'the order over the values').toBeNull();

		const row = [...sheet.querySelectorAll<HTMLElement>('.column .value')].find((one) =>
			one.textContent?.includes('runway')
		);
		expect(row, 'no column drew a value to tick').toBeTruthy();
		row?.click();
		flushSync();
		expect(decodeURIComponent(held.gone[0] ?? '')).toContain('runway');
	});

	it('holds only the orders on a screen that orders and does not filter', async () => {
		const sheet = await openSheet({ filterable: 'Nothing to filter here', sorts: ORDERS });

		expect(sheet.querySelector('[aria-label="Sort by"]')).not.toBeNull();
		expect(sheet.querySelector('.facet-rows')).toBeNull();
		expect(sheet.querySelector('.sheet-foot')).toBeNull();
	});

	it('counts what is left at its foot, and that press shows the files', async () => {
		const sheet = await openSheet({ filterable: true, count: 1762 });
		const foot = [...sheet.querySelectorAll<HTMLElement>('.sheet-foot button')];
		expect(foot.map((one) => one.textContent?.trim())).toEqual(['Clear all', 'Show 1,762 files']);
		foot[0].click();
		expect(held.gone).toEqual(['/browse?']);
		foot[1].click();
		flushSync();
		expect(screenBar.open).toBeNull();
	});

	it('keeps the saved filters behind a row, with the press that adds one', async () => {
		const sheet = await openSheet({ filterable: true });
		const row = sheet.querySelector<HTMLElement>('[data-facet="saved"]')!;
		expect(row.querySelector('.says')?.textContent).toBe('2');
		row.click();
		flushSync();
		expect(sheet.querySelector('[aria-label="Saved filters"]')?.textContent).toContain('PMV');
		const add = [...sheet.querySelectorAll<HTMLElement>('button')].find((one) =>
			one.textContent?.includes('Add to saved filters')
		);
		add!.click();
		flushSync();
		expect(document.querySelector('[role="dialog"]')).not.toBeNull();
	});

	it('names a folder by its name, as its chip does', async () => {
		const sheet = await openSheet({ filterable: true }, '?in=clips');
		expect(sheet.querySelector('[data-facet="in"] .says')?.textContent?.trim()).toBe('clips');
	});

	it('shuts on Escape, and the bar hears it', async () => {
		await openSheet({ filterable: true, sorts: ORDERS });
		document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();
		expect(screenBar.open).toBeNull();
	});

	it('is not drawn at all on a desktop window, where the drawer is the frame', async () => {
		await openSheet({ filterable: true, sorts: ORDERS });
		phoneWidth.yes = false;
		flushSync();
		expect(host?.querySelector('aside.drawer')).toBeNull();
	});
});

describe('the columns, which are the half that writes through the seam', () => {
	it('ticking a column NAVIGATES while nothing is being edited', async () => {
		draw('?tags=beach');
		await openPanel();

		const row = columnRow('runway');
		expect(row, 'no column drew a value to tick').toBeTruthy();
		row?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		expect(decodeURIComponent(held.gone[0])).toContain('runway');
	});

	it('ticking a column writes the DRAFT while one is, and leaves the screen alone', async () => {
		draw('?tags=beach');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'people=Anna',
			kind: 'asset'
		};
		flushSync();

		const row = columnRow('runway');
		expect(row, 'no column drew a value to tick').toBeTruthy();
		row?.click();
		flushSync();

		expect(held.gone, 'the screen was navigated by a tick during an edit').toHaveLength(0);
		expect(savedSearches.editing?.draft).toContain('runway');
		expect(barChips()).toEqual(['tags: beach']);
	});

	it('a column reads its three states from the DRAFT while one is being edited', async () => {
		draw('?tags=beach');
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway',
			kind: 'asset'
		};
		flushSync();

		expect(columnRow('runway')?.className).toContain('on');
	});
});

describe('a wall of people, which narrows its own rows', () => {
	it('writes each picked value as its OWN parameter', async () => {
		drawOverPeople();
		await openPanel();

		const row = columnRow('Blonde');
		expect(row, 'no column drew a value to tick').toBeTruthy();
		row?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		expect(decodeURIComponent(held.gone[0])).toContain('hair_color=BLONDE');
	});

	it('a second value WIDENS the column rather than replacing the first', async () => {
		drawOverPeople('?hair_color=RED');
		await openPanel();

		columnRow('Blonde')?.click();
		flushSync();

		const gone = decodeURIComponent(held.gone[0] ?? '');
		expect(gone).toContain('hair_color=RED');
		expect(gone).toContain('hair_color=BLONDE');
		expect(gone, 'the values were joined the file wall s way').not.toContain('|');
	});

	it('gives a row TWO states here too, off and on', async () => {
		drawOverPeople('?hair_color=BLONDE');
		await openPanel();

		expect(columnRow('Blonde')?.className, 'the value did not read as chosen').toContain('on');
		columnRow('Blonde')?.click();
		flushSync();

		expect(decodeURIComponent(held.gone[0] ?? '')).not.toContain('hair_color');
	});

	it('draws a chip for a facet of the noun, and none for how the wall is PAGED', () => {
		drawOverPeople('?hair_color=BLONDE&sort=largest&from=01ABC&offset=60');

		expect(barChips()).toEqual(['Hair color: Blonde']);
	});

	it("offers the filters kept HERE, and none of the library's", () => {
		drawOverPeople();
		screenBar.show(FILTERS_PANEL);
		flushSync();

		expect(host?.querySelector('.bar-panel'), 'the panel is not drawn at all').not.toBeNull();
		expect(host?.textContent).toContain('Saved filters');
		expect(host?.textContent).toContain('Redheads');
		expect(host?.textContent, 'a filter about files was offered here').not.toContain(
			'Runway clips'
		);
	});

	it('still offers them over a wall of FILES, which is where they began', async () => {
		draw('?tags=beach');
		await openPanel();

		expect(host?.textContent).toContain('Saved filters');
		expect(host?.textContent).toContain('Runway clips');
		expect(host?.textContent, 'a filter about people was offered over files').not.toContain(
			'Redheads'
		);
	});
});

describe('a second click on a row, on every wall', () => {
	function drawAt(path: string, subject: 'asset' | 'person' | 'site' | 'tag', at = '') {
		if (drawn) unmount(drawn);
		host?.remove();
		held.url = new URL(`http://x${path}${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, subject });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	function firstRow(): HTMLElement | undefined {
		return host?.querySelector<HTMLElement>('.column .value') ?? undefined;
	}

	const WALLS = [
		['/browse', 'asset'],
		['/people', 'person'],
		['/sites', 'site'],
		['/tags', 'tag']
	] as const;

	for (const [path, subject] of WALLS) {
		it(`picks, then takes off, and never refuses, on ${path}`, async () => {
			drawAt(path, subject);
			await openPanel();
			const row = firstRow();
			expect(row, 'no column drew a value to click').toBeTruthy();
			row?.click();
			flushSync();
			const once = new URL(held.gone[0] ?? '', 'http://x');
			const picked = [...once.searchParams.entries()].filter(([name]) => name !== 'offset');
			expect(picked, 'the first click picked nothing').toHaveLength(1);
			expect(picked[0][1].startsWith('-'), 'the first click refused the value').toBe(false);

			drawAt(path, subject, once.search);
			await openPanel();
			expect(firstRow()?.className, 'the pick did not read as chosen').toContain('on');
			firstRow()?.click();
			flushSync();

			const twice = new URL(held.gone[0] ?? '', 'http://x');
			expect(twice.searchParams.has(picked[0][0]), 'the second click kept the value').toBe(false);
			expect(decodeURIComponent(twice.search), 'the second click refused it').not.toMatch(/=-/);
		});
	}

	it('takes a refused value off with one click, rather than cycling it back on', async () => {
		drawAt('/browse', 'asset', '?media=-runway');
		await openPanel();
		expect(firstRow()?.className, 'the refusal did not read as refused').toContain('out');
		firstRow()?.click();
		flushSync();

		expect(decodeURIComponent(held.gone[0] ?? '')).not.toContain('runway');
	});
});

describe('what the columns are counted against', () => {
	it('carries EVERY value of another column, not just the last one written', async () => {
		draw('?people=anna&people=-beth');
		await openPanel();

		const asked = vi
			.mocked(api.get)
			.mock.calls.find(
				([path, options]) =>
					path === '/assets/facets/columns' &&
					[(options as { query?: Record<string, unknown> })?.query?.facet].flat().includes('tags')
			);
		expect(asked, 'no column was counted at all, so this proves nothing').toBeTruthy();
		expect((asked?.[1] as { query?: Record<string, unknown> })?.query?.people).toEqual([
			'anna',
			'-beth'
		]);
	});
});

it('draws the chips a picked tile wrote, on a card tab whose wall is not files', () => {
	drawOverACardTab('?show=people&people=Jane+Else');

	expect(barChips()).toEqual(['people: Jane Else']);
});

describe('the username a wall is narrowed to', () => {
	const esmewrenfield = { id: 'ac1', username: 'esmewrenfield', site: 'SomeSite', person_id: null };

	function drawNarrowed(at: string, username: typeof esmewrenfield | { person_id: string } | null) {
		held.url = new URL(`http://x/browse${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, {
			filterable: true,
			username: username === null ? null : { ...esmewrenfield, ...username }
		});
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	it('says the username and its site, from what the page answered', () => {
		drawNarrowed('?username=ac1', esmewrenfield);

		expect(barChips()).toEqual(['username: @esmewrenfield on SomeSite']);
		expect(host?.querySelector('.filters a')).toBeNull();
	});

	it('opens the person behind the username when there is one', () => {
		drawNarrowed('?username=ac1', { person_id: 'p9' });

		expect(host?.querySelector<HTMLAnchorElement>('.filters a')?.getAttribute('href')).toBe(
			'/people/p9'
		);
	});

	it('takes the username off on its cross, and leaves every other filter where it was', () => {
		drawNarrowed('?username=ac1&tags=beach', esmewrenfield);

		expect(barChips()[0]).toBe('username: @esmewrenfield on SomeSite');
		host?.querySelector<HTMLElement>('.filters .chip .remove')?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		expect(held.gone[0]).not.toContain('username=');
		expect(held.gone[0]).toContain('tags=beach');
	});

	it('is still drawn, as "a username", before the page has named it', () => {
		drawNarrowed('?username=ac2', esmewrenfield);

		expect(barChips()).toEqual(['username: a username']);
		expect(host?.querySelector('.filters a')).toBeNull();
	});
});

describe('the folder a wall is narrowed to by its id', () => {
	const FOLDER = '01J5T6R7S8FGH1JKMNPQRSTVW2';

	function answeringFolders(names: Record<string, string>) {
		const usual = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, options) => {
			const id = String(path).match(/^\/library\/folders\/(.+)$/)?.[1];
			if (id !== undefined) {
				if (id in names) return { name: names[id] } as never;
				throw new Error('not found');
			}
			return usual(path, options);
		});
		return () => vi.mocked(api.get).mockImplementation(usual);
	}

	async function settle() {
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
	}

	it('names the folder rather than drawing its id', async () => {
		const restore = answeringFolders({ [FOLDER]: 'Holiday' });
		draw(`?in=${FOLDER}`);
		await settle();

		expect(barChips()).toEqual(['folder: Holiday']);
		restore();
	});

	it('says "a folder" where the folder cannot be named', async () => {
		const restore = answeringFolders({});
		draw(`?in=${FOLDER}`);
		await settle();

		expect(barChips()).toEqual(['folder: a folder']);
		restore();
	});

	it('draws a typed path as written, since it is words already', async () => {
		const restore = answeringFolders({});
		draw('?in=Downloads');
		await settle();

		expect(barChips()).toEqual(['folder: Downloads']);
		restore();
	});

	it('takes the folder off on its cross, and leaves every other filter where it was', async () => {
		const restore = answeringFolders({ [FOLDER]: 'Holiday' });
		draw(`?in=${FOLDER}&tags=beach`);
		await settle();

		const chip = [...(host?.querySelectorAll<HTMLElement>('.filters .chip') ?? [])].find((one) =>
			(one.textContent ?? '').includes('Holiday')
		);
		chip?.querySelector<HTMLElement>('.remove')?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		expect(held.gone[0]).not.toContain('in=');
		expect(held.gone[0]).toContain('tags=beach');
		restore();
	});
});

describe('the files of one History line', () => {
	function answeringSites(names: Record<string, string>) {
		const usual = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, options) => {
			const id = String(path).match(/^\/sites\/(.+)$/)?.[1];
			if (id !== undefined) {
				if (id in names) return { name: names[id] } as never;
				throw new Error('not found');
			}
			return usual(path, options);
		});
		return () => vi.mocked(api.get).mockImplementation(usual);
	}

	async function settle() {
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
	}

	it('says the Site, who filed and the day, and opens the Site where the line is', async () => {
		const restore = answeringSites({ s1: 'Instagram' });
		draw('?filed=s1~download~2023-11-14');
		await settle();

		expect(barChips()).toEqual(['filed under: Instagram by Sift on Nov 14, 2023']);
		expect(host?.querySelector<HTMLAnchorElement>('.filters a')?.getAttribute('href')).toBe(
			'/sites/s1'
		);
		restore();
	});

	it('says "a Site" where the Site cannot be named, and still draws the filter', async () => {
		const restore = answeringSites({});
		draw('?filed=s9~~');
		await settle();

		expect(barChips()).toEqual(['filed under: a Site by hand, with no date recorded']);
		expect(host?.querySelector('.filters a')).toBeNull();
		restore();
	});

	it('takes one line off on its cross, and leaves the other line and every filter', async () => {
		const restore = answeringSites({ s1: 'Instagram' });
		draw('?filed=s1~sift~2023-11-14&filed=s1~sift~2023-11-15&tags=beach');
		await settle();

		host?.querySelector<HTMLElement>('.filters .chip .remove')?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		const next = new URL(held.gone[0], 'http://x').searchParams;
		expect(next.getAll('filed')).toEqual(['s1~sift~2023-11-15']);
		expect(next.getAll('tags')).toEqual(['beach']);
		restore();
	});

	it('draws a line nobody could read as the address holds it, never dropping it', () => {
		draw('?filed=garbage');

		expect(barChips()).toEqual(['filed under: garbage']);
	});
});

describe('a kept filter saved on a username wall', () => {
	const esmewrenfield = { id: 'ac1', username: 'esmewrenfield', site: 'SomeSite', person_id: null };

	function drawOnAUsername(at: string) {
		held.url = new URL(`http://x/browse${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, username: esmewrenfield });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	it('can be kept when the username is the only thing narrowing the wall, and keeps it', async () => {
		vi.mocked(api.post).mockClear();
		drawOnAUsername('?username=ac1');

		const add = host?.querySelector<HTMLElement>('[aria-label="Add to saved filters"]');
		expect(add, 'nothing offered to keep a wall narrowed to a username').not.toBeNull();
		add?.click();
		flushSync();
		const named = document.querySelector<HTMLInputElement>('form#keep-filter input');
		named!.value = 'Her uploads';
		named!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		document
			.querySelector('form#keep-filter')
			?.dispatchEvent(new Event('submit', { cancelable: true }));
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();

		const sent = vi.mocked(api.post).mock.calls.find(([path]) => path === '/search/saved')?.[1] as
			{ body: { query: string } } | undefined;
		expect(sent, 'nothing was saved').toBeDefined();
		expect(new URLSearchParams(sent!.body.query).get('username')).toBe('ac1');
	});

	it.each([
		['a Tag', 'tags=beach', 'people=ada&tags=beach&own=people'],
		['another Person', 'people=wren', 'people=ada&people=wren&own=people']
	])("keeps a person's page with %s chosen as both", async (_what, chosen, both) => {
		vi.mocked(api.post).mockClear();
		held.url = new URL(`http://x/people/ada?${chosen}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, query: { people: 'ada' } });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		host.querySelector<HTMLElement>('[aria-label="Add to saved filters"]')?.click();
		flushSync();
		const named = document.querySelector<HTMLInputElement>('form#keep-filter input');
		named!.value = 'Ada at the beach';
		named!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		document
			.querySelector('form#keep-filter')
			?.dispatchEvent(new Event('submit', { cancelable: true }));
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();

		const sent = vi.mocked(api.post).mock.calls.find(([path]) => path === '/search/saved')?.[1] as
			{ body: { query: string } } | undefined;
		const pairs = (query: string) => [...new URLSearchParams(query)].map(String).sort();
		expect(pairs(sent!.body.query)).toEqual(pairs(both));
	});

	it('lists what it keeps as the bar draws it, and nothing on the list acts', () => {
		drawOnAUsername('?username=ac1');
		host?.querySelector<HTMLElement>('[aria-label="Add to saved filters"]')?.click();
		flushSync();

		const kept = document.querySelector('form#keep-filter [aria-label="The filters to save"]');
		expect(kept, 'the sheet lists nothing it keeps').not.toBeNull();
		const onTheBar = host?.querySelector('.narrows');
		expect(kept!.textContent?.replace(/\s+/g, ' ').trim()).toContain('esmewrenfield');
		expect(onTheBar!.textContent).toContain('esmewrenfield');
		expect(kept!.querySelector('a, button'), 'a chip in the sheet answers a press').toBeNull();
	});

	it('wears the funnel with a plus, not the floppy disk', () => {
		expect(
			codepoints,
			'the generated icon map predates this glyph: run `npm run fonts` (the build does)'
		).toHaveProperty('filter_plus');
		drawOnAUsername('?username=ac1');
		const glyph = (name: string) =>
			String.fromCodePoint(parseInt((codepoints as Record<string, string>)[name], 16));

		const drawnGlyph = host
			?.querySelector('[aria-label="Add to saved filters"] .icon')
			?.textContent?.trim();
		expect(drawnGlyph).toBe(glyph('filter_plus'));
		expect(drawnGlyph).not.toBe(glyph('save'));
	});

	it('puts the username back on when it is applied, where its chip names it again', async () => {
		savedSearches.items = [
			{ id: 'hers', name: 'Her beach', query: 'username=ac1&tags=beach', kind: 'asset' }
		];
		draw();
		await openPanel();

		const pill = [...(host?.querySelectorAll<HTMLElement>('.kept .name') ?? [])].find((one) =>
			one.textContent?.includes('Her beach')
		);
		pill?.click();
		flushSync();

		expect(held.gone).toHaveLength(1);
		const went = new URL(held.gone[0], 'http://x');
		expect(went.pathname).toBe('/browse');
		expect(went.searchParams.get('username')).toBe('ac1');
		expect(went.searchParams.get('tags')).toBe('beach');
	});

	it('names the wall only when the username matches too', () => {
		savedSearches.items = [
			{ id: 'hers', name: 'Her beach', query: 'username=ac1&tags=beach', kind: 'asset' }
		];
		drawOnAUsername('?username=ac1&tags=beach');
		expect(barChips()[0]).toContain('username: @esmewrenfield on SomeSite');
		expect(barChips().some((one) => one.includes('Her beach'))).toBe(true);
	});

	it('does not name the same filters without the username as that kept filter', () => {
		savedSearches.items = [
			{ id: 'hers', name: 'Her beach', query: 'username=ac1&tags=beach', kind: 'asset' }
		];
		draw('?tags=beach');

		expect(barChips().some((one) => one.includes('Her beach'))).toBe(false);
	});
});

describe('a kept filter goes on the screen it was pressed on', () => {
	function drawAt(path: string, published: Record<string, unknown>) {
		held.url = new URL(`http://x${path}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, ...published });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	function press(name: string) {
		const pill = [...(host?.querySelectorAll<HTMLElement>('.kept .name') ?? [])].find((one) =>
			one.textContent?.includes(name)
		);
		expect(pill, `no kept filter called ${name} was offered`).toBeDefined();
		pill?.click();
		flushSync();
	}

	it("stays on a person's Files tab, keeping the tab and replacing the filters", async () => {
		drawAt('/people/p1?show=files&tags=beach&from=01XYZ', { query: { people: 'Jane Doe' } });
		await openPanel();

		press('Runway clips');

		expect(held.gone).toHaveLength(1);
		const went = new URL(held.gone[0], 'http://x');
		expect(went.pathname, 'the person was left for the library').toBe('/people/p1');
		expect(went.searchParams.get('show')).toBe('files');
		expect(went.searchParams.getAll('tags')).toEqual(['runway']);
		expect(went.searchParams.get('people')).toBe('Anna');
		expect(went.searchParams.has('from')).toBe(false);
	});

	it('keeps a filter about people on the People wall', async () => {
		drawAt('/people?sort=largest', { subject: 'person' });
		await openPanel();

		press('Redheads');

		const went = new URL(held.gone[0], 'http://x');
		expect(went.pathname).toBe('/people');
		expect(went.searchParams.get('hair_color')).toBe('RED');
		expect(went.searchParams.get('sort'), "the screen's own order went with it").toBe('largest');
	});

	it("never switches the tab it was pressed on, and carries the kept filter's own order", async () => {
		savedSearches.items = [
			{
				id: 'looped',
				name: 'Shuffled beach',
				query: 'show=loops&tags=beach&sort=random&seed=7',
				kind: 'asset'
			}
		];
		drawAt('/people/p1?show=files&sort=newest', { query: { people: 'Jane Doe' } });
		await openPanel();

		press('Shuffled beach');

		const went = new URL(held.gone[0], 'http://x');
		expect(went.searchParams.getAll('show'), 'the press switched the tab').toEqual(['files']);
		expect(went.searchParams.get('tags')).toBe('beach');
		expect(went.searchParams.getAll('sort')).toEqual(['random']);
		expect(went.searchParams.get('seed')).toBe('7');
	});
});

describe('pointing at what narrows', () => {
	function drawOverACell() {
		held.url = new URL('http://x/theater');
		held.gone.length = 0;
		const pointing = {
			onmouseenter: vi.fn(),
			onmouseleave: vi.fn(),
			onfocus: vi.fn(),
			onblur: vi.fn()
		};
		const narrowing = {
			read: () => new URLSearchParams('tags=beach'),
			write: vi.fn(),
			pointing
		};
		screenBar.publish(owner, { filterable: true, narrowing });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		return pointing;
	}

	it('a kept filter lands through choose where the narrowing offers it, and through write otherwise', async () => {
		const choose = vi.fn();
		const write = vi.fn();
		held.url = new URL('http://x/theater');
		screenBar.publish(owner, {
			filterable: true,
			narrowing: { read: () => new URLSearchParams(''), write, choose }
		});
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		await openPanel();
		(
			host.querySelector(
				'button.kept-filter, [data-kept] button, .kept button'
			) as HTMLButtonElement | null
		)?.click();
		if (choose.mock.calls.length === 0) {
			const press = [...host.querySelectorAll('button')].find((one) =>
				one.textContent?.includes('Runway clips')
			);
			press?.click();
		}
		flushSync();
		expect(choose, 'a finished choice lands now').toHaveBeenCalledTimes(1);
		expect(write, 'and not as a tick').not.toHaveBeenCalled();
	});

	it("a chip's press lands through choose, while a tick in the panel still writes", async () => {
		const choose = vi.fn();
		const write = vi.fn();
		held.url = new URL('http://x/theater');
		screenBar.publish(owner, {
			filterable: true,
			narrowing: { read: () => new URLSearchParams('tags=beach'), write, choose }
		});
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		host.querySelector<HTMLElement>('.chip .body')?.click();
		flushSync();
		expect(choose, 'the chip waited like a tick').toHaveBeenCalledTimes(1);
		expect(choose.mock.calls[0][0].toString()).toBe('tags=-beach');
		expect(write).not.toHaveBeenCalled();

		await openPanel();
		columnRow('runway')?.click();
		flushSync();
		expect(write, 'a tick in the panel no longer writes').toHaveBeenCalledTimes(1);
		expect(choose).toHaveBeenCalledTimes(1);
	});

	it('lights the cells from a chip and from a column', async () => {
		const pointing = drawOverACell();

		host?.querySelector('.narrows')?.dispatchEvent(new MouseEvent('mouseenter'));
		expect(pointing.onmouseenter, 'pointing at a chip lit nothing').toHaveBeenCalledTimes(1);

		await openPanel();
		host?.querySelector('.columns')?.dispatchEvent(new MouseEvent('mouseenter'));
		expect(pointing.onmouseenter, 'pointing at a column lit nothing').toHaveBeenCalledTimes(2);
	});

	it('does not light the cells from a column that is editing a kept filter', async () => {
		const pointing = drawOverACell();
		await openPanel();
		savedSearches.editing = {
			id: 'kept',
			name: 'Runway clips',
			draft: 'tags=runway&people=Anna',
			kind: 'asset'
		};
		flushSync();

		host?.querySelector('.columns')?.dispatchEvent(new MouseEvent('mouseenter'));
		expect(
			pointing.onmouseenter,
			'a draft that is not on screen lit the wall'
		).not.toHaveBeenCalled();
	});
});

describe('a wall of things reads a refusal and the words as the wall of files does', () => {
	function drawOver(path: string, subject: 'asset' | 'person' | 'site', at = '') {
		held.url = new URL(`http://x${path}${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, subject });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	function countedWith(path: string): Record<string, unknown> | undefined {
		const asked = vi
			.mocked(api.get)
			.mock.calls.filter(([where]) => where === path || where === `${path}/columns`)
			.at(-1);
		return (asked?.[1] as { query?: Record<string, unknown> } | undefined)?.query;
	}

	it('refuses one value from its chip and leaves the other values of that facet', () => {
		drawOverPeople('?hair_color=BLONDE&hair_color=RED');
		const chip = host?.querySelectorAll<HTMLElement>('.filters .chip')[1];
		const press = chip?.querySelector<HTMLElement>('button.body');
		expect(press, 'the chip on a wall of people offered no refusal').toBeTruthy();
		press?.click();
		flushSync();

		const gone = new URL(held.gone[0] ?? '', 'http://x');
		expect(gone.searchParams.getAll('hair_color')).toEqual(['BLONDE', '-RED']);
	});

	it('refuses a Site from its chip on Downloads, which reads the minus as every wall does', () => {
		held.url = new URL('http://x/downloads?site=YouTube');
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, subject: 'download' });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();

		const press = host?.querySelector<HTMLElement>('.filters .chip button.body');
		expect(press, 'the Downloads chip offered no refusal').toBeTruthy();
		press?.click();
		flushSync();

		const gone = new URL(held.gone[0] ?? '', 'http://x');
		expect(gone.searchParams.getAll('site')).toEqual(['-YouTube']);
	});

	it('refuses one value on a wall of files and keeps the other value of the same name', () => {
		draw('?media=image&media=-video');
		const chip = host?.querySelectorAll<HTMLElement>('.filters .chip')[0];
		chip?.querySelector<HTMLElement>('button.body')?.click();
		flushSync();

		const gone = new URL(held.gone[0] ?? '', 'http://x');
		expect(gone.searchParams.getAll('media')).toEqual(['-video|image']);
	});

	it('keeps a refused value when another value in its column is picked', async () => {
		drawOver('/people', 'person', '?hair_color=-RED');
		await openPanel();
		const row = [...(host?.querySelectorAll<HTMLElement>('.column .value') ?? [])].find((one) =>
			/blonde/i.test(one.textContent ?? '')
		);
		expect(row, 'the hair colour column drew nothing to pick').toBeTruthy();
		row?.click();
		flushSync();

		const gone = new URL(held.gone[0] ?? '', 'http://x');
		expect(gone.searchParams.getAll('hair_color').sort()).toEqual(['-RED', 'BLONDE']);
	});

	it('counts a wall of things under its words, as a name matched anywhere', async () => {
		drawOver('/sites', 'site', '?q=gram');
		await openPanel();

		const query = countedWith('/sites/facets');
		expect(query, 'no column was counted at all, so this proves nothing').toBeTruthy();
		expect(query?.prefix).toBe('gram');
		expect(query?.anywhere).toBe('true');
		expect(query?.q, 'the words went as a parameter the route drops').toBeUndefined();
	});

	it('hands the words to the file route as they are', async () => {
		drawOver('/browse', 'asset', '?q=beach');
		await openPanel();

		const query = countedWith('/assets/facets');
		expect(query?.q).toBe('beach');
		expect(query?.prefix).toBeUndefined();
	});
});

describe('a chip naming a thing by its id', () => {
	const NETWORK = '01ARZ3NDEKTSV4RRFFQ69G5FAV';

	it('draws the network by name, asked of its own page, rather than drawing the id', async () => {
		held.url = new URL(`http://x/sites?parent=${NETWORK}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, subject: 'site' });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();

		expect(vi.mocked(api.get).mock.calls.some(([path]) => path === `/sites/${NETWORK}`)).toBe(true);
		expect(barChips()).toEqual(['Network: Harbour Network']);
	});
});

describe('a chip on a wall of files naming a thing by its id', () => {
	async function drawnWith(at: string, answer: (path: string) => unknown) {
		const usual = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, options) => {
			const said = answer(path);
			return said === undefined ? usual(path, options) : (said as never);
		});
		try {
			draw(at);
			for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
			flushSync();
			return barChips().join(' ');
		} finally {
			vi.mocked(api.get).mockImplementation(usual);
		}
	}

	it.each([
		['people', '/people/', '01ARZ3NDEKTSV4RRFFQ69G5FC0'],
		['tags', '/tags/', '01ARZ3NDEKTSV4RRFFQ69G5FC1'],
		['sites', '/sites/', '01ARZ3NDEKTSV4RRFFQ69G5FC2'],
		['collections', '/collections/', '01ARZ3NDEKTSV4RRFFQ69G5FC3'],
		['photo_sets', '/photo-sets/', '01ARZ3NDEKTSV4RRFFQ69G5FC4'],
		['songs', '/songs/', '01ARZ3NDEKTSV4RRFFQ69G5FC5']
	])('draws %s by the name its own read gives', async (facet, read, id) => {
		const chips = await drawnWith(`?${facet}=${id}`, (path) =>
			path === `${read}${id}` ? { name: 'Esme Wrenfield' } : undefined
		);
		expect(chips).toContain('Esme Wrenfield');
		expect(chips).not.toContain(id);
	});

	it('says a thing whose read answers 404 no longer exists', async () => {
		const GONE = '01ARZ3NDEKTSV4RRFFQ69G5FC6';
		const chips = await drawnWith(`?people=${GONE}`, (path) => {
			if (path === `/people/${GONE}`) throw Object.assign(new Error('gone'), { status: 404 });
			return undefined;
		});
		expect(chips).toContain('people: a Person who no longer exists');
		expect(chips).not.toContain(GONE);
	});
});

describe('a chip naming one file by its id', () => {
	const SEEN = '01ARZ3NDEKTSV4RRFFQ69G5FB0';
	const UNSEEN = '01ARZ3NDEKTSV4RRFFQ69G5FB1';

	async function drawnWith(at: string) {
		const usual = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, options) => {
			if (path === `/assets/${SEEN}`)
				return { title: null, filename: 'Golden hour.mp4', original_filename: null } as never;
			if (path === `/assets/${UNSEEN}`) throw new Error('not found');
			return usual(path, options);
		});
		try {
			draw(at);
			for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
			flushSync();
			return barChips();
		} finally {
			vi.mocked(api.get).mockImplementation(usual);
		}
	}

	it('draws a similar-files filter as the file it is about', async () => {
		const chips = await drawnWith(`?like=${SEEN}`);
		expect(chips.join(' ')).toContain('Golden hour.mp4');
		expect(chips.join(' ')).not.toContain(SEEN);
	});

	it('names a same-music filter the same way', async () => {
		const chips = await drawnWith(`?same_music=${SEEN}`);
		expect(chips.join(' ')).toContain('Golden hour.mp4');
	});

	it('goes on drawing the id for a file this viewer may not have', async () => {
		const chips = await drawnWith(`?like=${UNSEEN}`);
		expect(chips.join(' ')).toContain(UNSEEN);
	});
});

describe('a chip naming one person by their id', () => {
	const PERSON = '01ARZ3NDEKTSV4RRFFQ69G5FC0';

	it('draws the folder files with a face still unnamed as the person they are filed under', async () => {
		const usual = vi.mocked(api.get).getMockImplementation()!;
		vi.mocked(api.get).mockImplementation(async (path, options) => {
			if (path === `/people/${PERSON}`) return { name: 'Marisol Vane' } as never;
			return usual(path, options);
		});
		try {
			draw(`?unnamed_face=${PERSON}`);
			for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
			flushSync();
			const chips = barChips().join(' ');
			expect(chips).toContain('Marisol Vane');
			expect(chips).not.toContain(PERSON);
		} finally {
			vi.mocked(api.get).mockImplementation(usual);
		}
	});
});

describe('the words a wall is searched by', () => {
	function drawOnLoops(at: string) {
		held.url = new URL(`http://x/loops${at}`);
		held.gone.length = 0;
		screenBar.publish(owner, { filterable: true, words: 'called' });
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		flushSync();
	}

	it('draws the words a wall keeps under its own name as the words chip', () => {
		drawOnLoops('?called=dusk');
		expect(barChips()).toContain('words: dusk');
	});

	it('takes them off with the chip cross, and leaves the rest of the address alone', () => {
		drawOnLoops('?called=dusk&tags=beach');
		host?.querySelector<HTMLElement>('[aria-label="Remove the words dusk"]')?.click();
		flushSync();

		const went = new URL(held.gone.at(-1) ?? '', 'http://x');
		expect(went.searchParams.get('called')).toBeNull();
		expect(went.searchParams.get('tags')).toBe('beach');
	});

	it('draws no second chip for `q` words where the wall names none of its own', () => {
		draw('?called=dusk');
		expect(barChips().some((chip) => chip.startsWith('words:'))).toBe(false);
	});

	it("leaves a wall of people's typed words to its own field: no chip, and the bar stays down", async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			text: 'mel',
			clauses: [],
			terms: {},
			problems: []
		}));
		drawOverPeople('?q=mel');
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();

		expect(barChips().some((chip) => chip.startsWith('words:'))).toBe(false);
		expect(
			host?.querySelector('.bar-fold.folded'),
			'the typed words dropped the bar'
		).not.toBeNull();
	});

	it("keeps a wall of people's typed words when its filters are cleared", async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			text: 'mel',
			clauses: [],
			terms: {},
			problems: []
		}));
		drawOverPeople('?q=mel&hair_color=RED');
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
		[...(host?.querySelectorAll<HTMLButtonElement>('button') ?? [])]
			.find((one) => one.textContent?.trim() === 'Clear all')
			?.click();
		flushSync();

		const went = new URL(held.gone.at(-1) ?? '', 'http://x');
		expect(went.searchParams.get('hair_color')).toBeNull();
		expect(went.searchParams.get('q')).toBe('mel');
	});

	it('takes the typed words off `q` with their cross, keeping every clause', async () => {
		vi.mocked(api.get).mockImplementationOnce(async () => ({
			text: 'dusk',
			clauses: [{ field: 'tags', values: ['beach'], query: 'tags:beach' }],
			terms: {},
			problems: []
		}));
		draw('?q=tags%3Abeach+dusk');
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
		host?.querySelector<HTMLElement>('[aria-label="Remove the words dusk"]')?.click();
		flushSync();

		const went = new URL(held.gone.at(-1) ?? '', 'http://x');
		expect(went.searchParams.get('q')).toBe('tags:beach');
	});
});
