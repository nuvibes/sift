import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import { vault } from '$lib/shell/vault.svelte';

const asked: string[] = [];
const routes: string[] = [];

const byColumn = vi.hoisted(() => {
	type Asked = { query?: Record<string, unknown> };
	return (one: (path: string, options?: Asked) => Promise<unknown>) =>
		async (path: string, options?: Asked) => {
			if (path !== '/assets/facets/columns') return one(path, options);
			const facets = [options?.query?.facet ?? ''].flat().map(String);
			const columns = await Promise.all(
				facets.map((facet) =>
					one('/assets/facets', { ...options, query: { ...options?.query, facet } })
				)
			);
			return { columns };
		};
});

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				asked.push(String(options?.query?.facet ?? path));
				routes.push(path);
				return {
					facet: String(options?.query?.facet ?? ''),
					values: [{ value: 'video', count: 4242 }]
				};
			})
		)
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const FacetPanel = (await import('./FacetPanel.svelte')).default;
const { facetCounts } = await import('./facet-counts.svelte');

let host: HTMLElement | undefined;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	host?.remove();
	drawn = undefined;
	host = undefined;
	asked.length = 0;
	routes.length = 0;
	localStorage.clear();
	facetCounts.reset();
});

function draw(extra: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FacetPanel, {
		target: host,
		props: {
			query: {},
			onpick: () => {},
			onset: () => {},
			stance: () => 'off' as const,
			chosen: () => [],
			...extra
		}
	}) as Record<string, unknown>;
}

const WHOLE_FILE = readFileSync(
	join(dirname(fileURLToPath(import.meta.url)), 'FacetPanel.svelte'),
	'utf8'
);

const SOURCE = WHOLE_FILE.replace(/\/\*[\s\S]*?\*\//g, ' ')
	.replace(/<!--[\s\S]*?-->/g, ' ')
	.replace(/\/\/[^\n]*/g, ' ');

const DIMENSIONS = readFileSync(
	join(dirname(fileURLToPath(import.meta.url)), 'filter-types.ts'),
	'utf8'
);

const EMPTY = /\bNo (files?|tags?) here |Nothing to filter by here/;

describe('what the panel asks the server for', () => {
	it("counts every column within the target's own narrowing, that column's own included", async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockClear();
		draw({
			lead: ['media', 'people'],
			query: { media: 'video', people: 'someone' },
			within: { media: 'video|gif' }
		});
		await Promise.resolve();
		await Promise.resolve();
		const sent = Object.fromEntries(
			vi
				.mocked(api.get)
				.mock.calls.filter(([path]) => String(path).includes('facet'))
				.map(([, options]) => {
					const query = (options as { query: Record<string, unknown> }).query;
					return [String(query.facet), query];
				})
		);

		expect(sent.media?.media, 'the Media column counts within the cell').toBe('video|gif');
		expect(sent.people?.media, 'and every other column too, beside the pick').toEqual([
			'video',
			'video|gif'
		]);
	});

	it('asks about the columns it opens with', async () => {
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked.length, 'the panel asked the server for nothing at all').toBeGreaterThan(0);
	});

	it('never asks it to group files by a date, once that column is on screen', async () => {
		draw();
		const further = host!.querySelector('[aria-label="Show more filters"]') as HTMLElement;
		expect(further, 'the panel draws no way to reach the later columns').not.toBeNull();

		const dateColumnShowing = () => host!.querySelector('.when') !== null;
		for (let press = 0; press < 40 && !dateColumnShowing(); press += 1) {
			further.click();
			flushSync();
		}
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));

		expect(
			dateColumnShowing(),
			'the date column was never paged to, so the check below is empty'
		).toBe(true);
		const firstFive = ['media', 'tags', 'people', 'in', 'rating'];
		expect(
			asked.some((key) => !firstFive.includes(key)),
			'the later columns were never reached'
		).toBe(true);
		expect(asked, 'the server has no such dimension and answers 422').not.toContain('added');
	});

	it('and it still asks about real dimensions, so the refusal is specific', async () => {
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toContain('media');
		expect(asked).toContain('tags');
	});

	it('the column is still offered, and says once that it is a span', () => {
		expect(DIMENSIONS).toContain("key: 'added'");
		expect(
			DIMENSIONS.match(/span: true/g),
			'the span-ness is declared somewhere other than once, in the list'
		).toHaveLength(1);
		expect(
			SOURCE.match(/facet === 'added'/g),
			'the markup is deciding again, separately, which column is a span'
		).toBeNull();
	});
});

describe('what somebody sees when the panel opens again', () => {
	it('draws the numbers it already had, with no round trip to wait for', async () => {
		draw();
		flushSync();
		await new Promise((settle) => setTimeout(settle, 0));
		expect(host!.textContent, 'the first open never got its counts').toContain('video');

		unmount(drawn!);
		host!.remove();
		drawn = undefined;

		draw();
		flushSync();

		expect(host!.textContent, 're-opening the panel threw away counts it already had').toContain(
			'video'
		);
	});

	it('cannot show counts taken while the vault was open once it has been shut', async () => {
		const STORE = readFileSync(
			join(dirname(fileURLToPath(import.meta.url)), 'facet-counts.svelte.ts'),
			'utf8'
		);
		expect(STORE).toMatch(/function keyOf[\s\S]*?vault\.generation/);
	});

	it('opens on counts the bar asked for before it opened, with no "Counting..." frame', async () => {
		facetCounts.ask({
			noun: 'asset',
			facets: ['media', 'tags', 'people', 'in', 'rating'],
			query: {},
			within: {}
		});
		await new Promise((settle) => setTimeout(settle, 0));
		asked.length = 0;
		draw();
		flushSync();
		expect(host!.textContent).toContain('video');
		expect(host!.textContent).not.toContain('Counting');
		expect(asked, 'the panel asked again for counts it was handed').toEqual([]);
	});
});

describe('the columns somebody chose', () => {
	const KEY = 'sift.filters.columns.asset';

	it('opens on what was remembered rather than on the first five', async () => {
		localStorage.setItem(KEY, 'vcodec,acodec,rating,viewed,duration');
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toContain('vcodec');
		expect(asked).toContain('acodec');
		expect(asked).not.toContain('media');
	});

	it('writes down what it ends up showing', async () => {
		draw();
		await Promise.resolve();

		expect(localStorage.getItem(KEY)).toBe('media,tags,people,in,rating');
	});

	it('drops a dimension this version no longer has, and fills the gap', async () => {
		localStorage.setItem(KEY, 'vcodec,knitting,acodec');
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).not.toContain('knitting');
		expect(asked).toHaveLength(5);
	});

	it('drops a duplicate rather than spending two columns saying one thing', async () => {
		localStorage.setItem(KEY, 'vcodec,vcodec,vcodec');
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked.filter((one) => one === 'vcodec')).toHaveLength(1);
		expect(asked).toHaveLength(5);
	});
});

describe('a column that admits it is hiding values', () => {
	function answering(howMany: number) {
		const values = Array.from({ length: howMany }, (_, at) => ({ value: `v${at}`, count: at }));
		return async (path: string, options?: { query?: Record<string, unknown> }) => {
			asked.push(String(options?.query?.facet ?? path));
			routes.push(path);
			return { facet: String(options?.query?.facet ?? ''), values };
		};
	}

	async function boxesAfter(howMany: number) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(byColumn(answering(howMany)) as never);
		draw();
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		const asksTheServer = ['Folder', 'Tags', 'People']
			.map((name) => `input[aria-label="Filter the ${name} list"]`)
			.join(', ');
		const columns = [...(host?.querySelectorAll('.column') ?? [])].filter(
			(one) => !one.querySelector(asksTheServer)
		);
		return {
			boxes: columns.filter((one) => one.querySelector('input.narrow')).length,
			more: columns.filter((one) => one.querySelector('.show-more')).length
		};
	}

	it('offers no box while every value it has is already on screen', async () => {
		expect(await boxesAfter(5)).toEqual({ boxes: 0, more: 0 });
	});

	it('offers a box the moment it starts hiding one', async () => {
		const shown = await boxesAfter(6);
		expect(shown.more).toBeGreaterThan(0);
		expect(shown.boxes).toBe(shown.more);
	});
});

describe('a column longer than its first few', () => {
	it('offers the next few and says no count', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path, options) => ({
				facet: String(options?.query?.facet ?? ''),
				values: Array.from({ length: 200 }, (_, at) => ({ value: `v${at}`, count: 900 - at }))
			})) as never
		);
		draw();
		await vi.waitFor(() => {
			flushSync();
			expect(host?.querySelector('.show-more [data-step="more"]')).not.toBeNull();
		});
		expect(host?.querySelector('.show-more .count')).toBeNull();
		expect(host?.textContent).not.toContain('of 200');
	});
});

describe('the Folder column box, which asks the server', () => {
	let answerTheBroadText = () => {};

	async function drawFolders() {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				asked.push(options?.query?.match === undefined ? facet : `${facet}~${options.query.match}`);
				routes.push(path);
				if (options?.query?.match === 'b') {
					await new Promise<void>((done) => (answerTheBroadText = done));
					return { facet, values: [{ value: 'Stale', count: 1 }] };
				}
				if (options?.query?.match !== undefined) {
					return { facet, values: [{ value: 'Bunnies', count: 7021 }] };
				}
				return { facet, values: facet === 'in' ? [{ value: 'bunny hill', count: 871 }] : [] };
			}) as never
		);
		draw({ lead: ['in'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}

	function rows(): string[] {
		const column = host?.querySelector('.column');
		return [...(column?.querySelectorAll('.value') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);
	}

	async function until(expected: string[]) {
		await vi.waitFor(() => {
			flushSync();
			expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual(expected);
		});
	}

	it('offers its box however short its list, and finds what the list does not hold', async () => {
		await drawFolders();
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement | null;
		expect(box, 'the Folder column offered no box').not.toBeNull();

		box!.value = 'bunn';
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual(['bunny hill']);

		await until(['Bunnies']);
		expect(asked).toContain('in~bunn');
		expect(routes).toContain('/assets/facets');
	});

	it('draws no box over a column with nothing in it, until text typed there needs one', async () => {
		const { api } = await import('$lib/api/client');
		let values = [{ value: 'nw1', label: 'Neve Arbor', count: 3 }];
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				return { facet, values: options?.query?.match === undefined ? values : [] };
			}) as never
		);
		const column = () => host!.querySelector('.column')!;
		const box = () => column().querySelector<HTMLInputElement>('input.narrow');
		const settled = async () => {
			await new Promise((done) => setTimeout(done, 0));
			flushSync();
		};
		const type = (text: string) => {
			box()!.value = text;
			box()!.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		};

		draw({ lead: ['network'] });
		await settled();
		expect(box(), 'a column with one value lost its box').not.toBeNull();
		type('zz');
		expect(column().textContent).toContain('No matches.');
		expect(box(), 'the text can no longer be changed').not.toBeNull();

		values = [];
		facetCounts.reset();
		libraryChanges.generation += 1;
		await settled();
		expect(column().textContent).toContain('No matches.');
		expect(box(), 'the box went with its text still in it').not.toBeNull();
		type('');
		expect(box(), 'an empty column drew a box').toBeNull();
		expect(column().textContent).toContain('No file here is from a Site in a network.');
	});

	it('keeps what it found on screen while a pick, or one more letter, asks again', async () => {
		await drawFolders();
		const names = () => rows().map((one) => one.replace(/[\d,]+$/, '').trim());
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement;
		const type = (text: string) => {
			box.value = text;
			box.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		};
		type('bunn');
		await until(['Bunnies']);

		libraryChanges.generation += 1;
		flushSync();
		expect(names(), 'the list emptied while it was asked again').toEqual(['Bunnies']);
		await vi.waitFor(() => {
			flushSync();
			expect(asked.filter((one) => one === 'in~bunn')).toHaveLength(2);
		});

		type('bunni');
		expect(names(), 'one more letter lost what was found').toEqual(['Bunnies']);
	});

	it('drops what it found when Hidden is opened or locked', async () => {
		await drawFolders();
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement;
		box.value = 'bunn';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await until(['Bunnies']);
		vault.generation += 1;
		flushSync();
		expect(rows().some((one) => one.startsWith('Bunnies'))).toBe(false);
	});

	it('asks once for the last text typed, not once per key', async () => {
		await drawFolders();
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement;
		vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] });
		for (const text of ['b', 'bu', 'bun']) {
			box.value = text;
			box.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
			await vi.advanceTimersByTimeAsync(50);
		}
		await vi.advanceTimersByTimeAsync(200);
		vi.useRealTimers();
		expect(asked.filter((one) => one.startsWith('in~'))).toEqual(['in~bun']);
	});

	it('never lets a slow answer to older text replace the answer to newer text', async () => {
		await drawFolders();
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement;
		const type = (text: string) => {
			box.value = text;
			box.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		};
		type('b');
		await vi.waitFor(() => expect(asked).toContain('in~b'));
		type('bun');
		await until(['Bunnies']);
		answerTheBroadText();
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		expect(asked.filter((one) => one.startsWith('in~'))).toEqual(['in~b', 'in~bun']);
		expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual(['Bunnies']);
	});
});

describe('the People and Photo Sets boxes, which ask the server too', () => {
	async function drawColumn(facet: string) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				const asking = String(options?.query?.facet ?? '');
				asked.push(
					options?.query?.match === undefined ? asking : `${asking}~${options.query.match}`
				);
				routes.push(path);
				if (options?.query?.match !== undefined && asking === 'people') {
					return { facet: asking, values: [{ value: 'p-2', count: 7, label: 'Esme Wrenfield' }] };
				}
				if (options?.query?.match !== undefined) {
					return { facet: asking, values: [{ value: 'harbourside', count: 16 }] };
				}
				if (asking === 'people') {
					return { facet: asking, values: [{ value: 'p-1', count: 900, label: 'Elina Sorrel' }] };
				}
				if (asking === 'media') return { facet: asking, values: [{ value: 'video', count: 9 }] };
				return { facet: asking, values: [{ value: 'dunes', count: 900 }] };
			}) as never
		);
		draw({ lead: [facet] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}

	function rows(): string[] {
		const column = host?.querySelector('.column');
		return [...(column?.querySelectorAll('.value') ?? [])].map((one) =>
			(one.textContent ?? '')
				.replace(/[^\x20-\x7E]/g, '')
				.replace(/[\d,]+$/, '')
				.trim()
		);
	}

	async function typeInto(text: string) {
		const box = host?.querySelector('.column input.narrow') as HTMLInputElement | null;
		expect(box, 'the column offered no box').not.toBeNull();
		box!.value = text;
		box!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		const held = rows();
		await vi.waitFor(() => {
			flushSync();
			expect(rows(), 'the answer is not drawn').not.toEqual(held);
		});
	}

	it('finds a person the list does not hold, by name', async () => {
		await drawColumn('people');
		await typeInto('wren');
		expect(asked).toContain('people~wren');
		expect(rows()).toEqual(['Esme Wrenfield']);
	});

	it('finds a photo set the list does not hold', async () => {
		await drawColumn('photo_sets');
		await typeInto('rbours');
		expect(asked).toContain('photo_sets~rbours');
		expect(rows()).toEqual(['harbourside']);
	});

	it('asks the wall route for its named column', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				const asking = String(options?.query?.facet ?? '');
				routes.push(options?.query?.match === undefined ? path : `${path}~${options.query.match}`);
				if (options?.query?.match !== undefined) {
					return { facet: asking, values: [{ value: 't-2', count: 3, label: 'sea-cove' }] };
				}
				return { facet: asking, values: [{ value: 't-1', count: 90, label: 'harbour' }] };
			}) as never
		);
		draw({ subject: 'person', lead: ['tags'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		await typeInto('cove');
		expect(routes).toContain('/people/facets~cove');
		expect(rows()).toEqual(['sea-cove']);
	});

	it('keeps a column of fixed values in the browser', async () => {
		const { searchedOnTheServer } = await import('./facet-counts.svelte');
		for (const facet of ['media', 'rating', 'resolution', 'duration', 'size', 'released']) {
			expect(searchedOnTheServer('asset', facet), facet).toBe(false);
		}
		for (const facet of ['tags', 'people', 'sites', 'collections', 'photo_sets', 'network']) {
			expect(searchedOnTheServer('asset', facet), facet).toBe(true);
		}
		expect(searchedOnTheServer('person', 'tags')).toBe(true);
		expect(searchedOnTheServer('site', 'parent')).toBe(true);
		expect(searchedOnTheServer('song', 'artists')).toBe(true);
		expect(searchedOnTheServer('person', 'country')).toBe(true);
		expect(searchedOnTheServer('site', 'country')).toBe(false);
		for (const facet of ['hair_color', 'created', 'usernames', 'category']) {
			expect(searchedOnTheServer('person', facet), facet).toBe(false);
			expect(searchedOnTheServer('site', facet), facet).toBe(false);
			expect(searchedOnTheServer('tag', facet), facet).toBe(false);
		}
	});
});

describe('a column whose values are a LADDER', () => {
	const SHUFFLED = [
		{ value: '5m..<15m', count: 900 },
		{ value: '60m+', count: 12 },
		{ value: '0s..<1m', count: 400 },
		{ value: '30m..<60m', count: 80 },
		{ value: '1m..<3m', count: 700 },
		{ value: '3m..<5m', count: 500 },
		{ value: '15m..<30m', count: 300 }
	];

	async function drawDurationAnswering(values: { value: string; count: number }[]) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				asked.push(facet || path);
				routes.push(path);
				return { facet, values: facet === 'duration' ? values : [] };
			}) as never
		);
		draw({ lead: ['duration'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}

	function rows(): string[] {
		const column = host?.querySelector('.column');
		return [...(column?.querySelectorAll('.value') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);
	}

	function unfold() {
		const more = host?.querySelector('.column .show-more button') as HTMLElement | null;
		more?.click();
		flushSync();
	}

	function narrowTo(text: string) {
		const box = host?.querySelector('input.narrow') as HTMLInputElement | null;
		if (!box) throw new Error('the ladder offered no box to type in');
		box.value = text;
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
	}

	it('draws its bands in the order they were cut, whatever order they arrive in', async () => {
		await drawDurationAnswering(SHUFFLED);
		unfold();

		expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual([
			'Under 1 minute',
			'1 to 3 minutes',
			'3 to 5 minutes',
			'5 to 15 minutes',
			'15 to 30 minutes',
			'30 to 60 minutes',
			'60 minutes or more'
		]);
	});

	it('cuts at five and folds the tail, exactly like every other column', async () => {
		await drawDurationAnswering(SHUFFLED);

		expect(rows()).toHaveLength(5);
		expect(rows()[4]).toContain('15 to 30 minutes');
		const more = host?.querySelector('.column .show-more button');
		expect(more?.textContent).toContain('Show 2 more');
		expect(
			host?.querySelectorAll('.column:first-child input.narrow').length,
			'a ladder offered no box'
		).toBe(1);

		unfold();
		expect(rows()).toHaveLength(7);
	});

	it('narrows by the words on screen, not only by the stored band', async () => {
		await drawDurationAnswering(SHUFFLED);

		narrowTo('minutes');
		expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual([
			'1 to 3 minutes',
			'3 to 5 minutes',
			'5 to 15 minutes',
			'15 to 30 minutes',
			'30 to 60 minutes'
		]);

		narrowTo('60m+');
		expect(rows().map((one) => one.replace(/[\d,]+$/, '').trim())).toEqual(['60 minutes or more']);
	});

	it.each([
		[
			5,
			['10', '9', '8', '7', '6', '5', '4', '3', '2', '1'],
			['Not rated', '5 stars', '4 stars', '3 stars', '2 stars', '1 star']
		],
		[10, ['10', '9', '2', '1'], ['Not rated', '10 stars', '9 stars', '2 stars', '1 star']]
	] as const)(
		'lists Not rated, then the most stars first, on the scale of %i',
		async (scale, stored, expected) => {
			const { ratingScale } = await import('$lib/library/rating.svelte');
			const { api } = await import('$lib/api/client');
			const values = [
				...stored.toReversed().map((value) => ({ value, count: 1 })),
				{ value: 'none', count: 1 }
			];
			vi.mocked(api.get).mockImplementation(
				byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
					const facet = String(options?.query?.facet ?? '');
					return { facet, values: facet === 'rating' ? values : [] };
				}) as never
			);
			ratingScale.stars = scale;
			try {
				draw({ lead: ['rating'] });
				await new Promise((done) => setTimeout(done, 0));
				flushSync();
				unfold();
				expect(rows().map((one) => one.replace(/\s*[\d,]+$/, ''))).toEqual(expected);
			} finally {
				ratingScale.forget();
			}
		}
	);

	it('keeps a band it has never heard of, at the end', async () => {
		await drawDurationAnswering([{ value: '2h+', count: 3 }, ...SHUFFLED]);
		unfold();

		expect(rows()).toHaveLength(8);
		expect(rows()[7]).toContain('2h+');
	});
});

describe('the columns an EDIT opens on', () => {
	function headings(): string[] {
		return [...(host?.querySelectorAll('.column > .asks > button') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);
	}

	it('leads with the dimensions it was handed', async () => {
		draw({ lead: ['rating', 'duration'] });
		flushSync();

		expect(headings().slice(0, 2)).toEqual(['Rating', 'Duration']);
	});

	it('keeps everything else in its ordinary order behind them', async () => {
		draw({ lead: ['rating'] });
		flushSync();

		expect(headings()).toEqual(['Rating', 'Media type', 'Tags', 'People', 'Folder']);
	});

	it('still pages', async () => {
		draw({ lead: ['rating'] });
		const further = host!.querySelector('[aria-label="Show more filters"]') as HTMLElement;
		further.click();
		flushSync();

		expect(headings()[0]).not.toBe('Rating');
	});

	it("does not write the app's own choice down as the person's", async () => {
		localStorage.setItem('sift.filters.columns.asset', 'vcodec,acodec,media,tags,people');
		draw({ lead: ['rating', 'duration'] });
		flushSync();

		expect(localStorage.getItem('sift.filters.columns.asset')).toBe(
			'vcodec,acodec,media,tags,people'
		);
	});

	it('opens on the remembered columns again once the lead is gone', async () => {
		localStorage.setItem('sift.filters.columns.asset', 'vcodec,acodec,media,tags,people');
		draw();
		flushSync();

		expect(headings()[0]).toBe('Video codec');
	});
});

describe('the columns belong to the noun on the wall', () => {
	it('opens on the PERSON columns, in the order that noun declares', async () => {
		draw({ subject: 'person' });
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toEqual(['gender', 'hair_color', 'eye_color', 'ethnicity', 'country']);
	});

	it('opens on the FILE columns when no noun is named, which is what six screens are', async () => {
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toEqual(['media', 'tags', 'people', 'in', 'rating']);
	});

	it('counts through that noun s own route, never the file one', async () => {
		draw({ subject: 'site' });
		await Promise.resolve();
		await Promise.resolve();

		expect(new Set(routes)).toEqual(new Set(['/sites/facets']));
		expect(asked).toEqual(['parent', 'tags', 'enriched', 'usernames', 'cover']);
	});

	it('remembers a choice of columns PER NOUN', async () => {
		localStorage.setItem('sift.filters.columns.asset', 'vcodec,acodec,media,tags,people');
		localStorage.setItem('sift.filters.columns.person', 'age,tags,enriched,cover,gender');
		draw({ subject: 'person' });
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toEqual(['age', 'tags', 'enriched', 'cover', 'gender']);
	});

	it('moves the old note, which was the file wall s, rather than dropping it', async () => {
		localStorage.setItem('sift.filters.columns', 'vcodec,acodec,rating,viewed,duration');
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(localStorage.getItem('sift.filters.columns.asset')).toBe(
			'vcodec,acodec,rating,viewed,duration'
		);
		expect(localStorage.getItem('sift.filters.columns'), 'the old key was left behind').toBeNull();
		expect(asked).toContain('vcodec');
	});
});

describe('what a column draws', () => {
	async function answering(values: unknown[]) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (path: string, options?: { query?: Record<string, unknown> }) => {
				asked.push(String(options?.query?.facet ?? path));
				routes.push(path);
				return { facet: String(options?.query?.facet ?? ''), values };
			}) as never
		);
	}

	it('reads the COUNT the server sends, which is of the noun and not of files', async () => {
		await answering([{ value: 'video', count: 4242 }]);
		draw();
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.textContent).toContain((4242).toLocaleString());
	});

	it('groups a count the way every count on screen is written', async () => {
		await answering([{ value: 'image', count: 25000 }]);
		draw();
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.querySelector('.files')?.textContent).toBe('25,000');
	});

	it('names a kind of file in the Media column with the noun the screen uses', async () => {
		await answering([{ value: 'gif', count: 3 }]);
		draw();
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		const names = [...host!.querySelectorAll('.name')].map((one) => one.textContent?.trim());
		expect(names).toContain('GIFs');
	});

	it('reads the NAME the server sent beside an id, rather than drawing the id', async () => {
		await answering([{ value: '01J5T6R7S8N9P0QAZ2WSX3EDC4', count: 12, label: 'Beach' }]);
		draw({ subject: 'person' });
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.textContent).toContain('Beach');
		expect(host!.textContent, 'the raw id reached the screen').not.toContain('01J5T6R7S8');
	});

	it('keeps an empty column, with its heading and a sentence saying why', async () => {
		await answering([]);
		draw({ subject: 'tag' });
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.querySelectorAll('.column').length, 'the empty columns were dropped').toBe(5);
		expect([...host!.querySelectorAll('.column')].map((one) => one.textContent)).toEqual([
			expect.stringContaining(
				' What this column shows \ue574 Category  \ue5cf       No Tag here has a category.    '
			),
			expect.stringContaining(
				' What this column shows \uefb7 Part of  \ue5cf       No Tag here is part of another Tag.    '
			),
			expect.stringContaining(
				" What this column shows \uf7ec Enriched by  \ue5cf       There aren't any Tags to filter.    "
			),
			expect.stringContaining(
				" What this column shows \ue413 Has a cover photo  \ue5cf       There aren't any Tags to filter.    "
			),
			expect.stringContaining(
				' What this column shows \ue1a1 Created by  \ue5cf       No Tag here was created by you, Sift or a stash-box.    '
			)
		]);
		expect(host!.querySelector('[role="alert"]')).toBeNull();
	});

	it('says a column could not be loaded, and never that it holds nothing', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockRejectedValue(new Error('refused'));
		draw({ subject: 'tag' });
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		const said = [...host!.querySelectorAll('.column [role="alert"]')].map((one) =>
			one.textContent!.trim()
		);
		expect(said).toHaveLength(5);
		expect(new Set(said).size, 'each names its own column').toBe(5);
		for (const one of said)
			expect(one).toMatch(/^\S.* couldn't be loaded\. Reload the page to try again\.$/);
		expect(host!.textContent).not.toMatch(EMPTY);
	});

	it('says so for a box whose search was refused, until its text is typed over', async () => {
		vi.useFakeTimers();
		try {
			const { api } = await import('$lib/api/client');
			vi.mocked(api.get).mockImplementation(
				byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
					if (options?.query?.match === 'zz') throw new Error('refused');
					const values = options?.query?.match ? [] : [{ value: 'beach', count: 2 }];
					return { facet: String(options?.query?.facet ?? ''), values };
				}) as never
			);
			localStorage.setItem('sift.filters.columns.asset', 'tags');
			draw();
			await vi.advanceTimersByTimeAsync(0);
			flushSync();
			const box = host!.querySelector('.column input.narrow') as HTMLInputElement;
			for (const [text, alerts] of [
				['zz', 1],
				['zzz', 0]
			] as const) {
				box.value = text;
				box.dispatchEvent(new Event('input', { bubbles: true }));
				flushSync();
				expect(host!.querySelectorAll('.column [role="alert"]').length, text).toBe(0);
				await vi.advanceTimersByTimeAsync(200);
				flushSync();
				expect(host!.querySelectorAll('.column [role="alert"]').length, text).toBe(alerts);
			}
		} finally {
			vi.useRealTimers();
		}
	});
});

describe('pointing at the columns', () => {
	it('tells the screen when the pointer arrives and when it leaves', () => {
		const pointing = {
			onmouseenter: vi.fn(),
			onmouseleave: vi.fn(),
			onfocus: vi.fn(),
			onblur: vi.fn()
		};
		draw({ pointing });

		const columns = host?.querySelector('.columns');
		expect(columns, 'no block of columns was drawn').toBeTruthy();
		columns?.dispatchEvent(new MouseEvent('mouseenter'));
		expect(pointing.onmouseenter, 'pointing at a column lit nothing').toHaveBeenCalledTimes(1);
		columns?.dispatchEvent(new MouseEvent('mouseleave'));
		expect(pointing.onmouseleave).toHaveBeenCalledTimes(1);
	});

	it('draws the same columns on a screen that hands it nothing', () => {
		draw();
		expect(host?.querySelector('.columns')).toBeTruthy();
	});
});

describe('a column of numbers, and a column the wall is made of', () => {
	function firstColumn(): string[] {
		const column = host?.querySelector('.column');
		return [...(column?.querySelectorAll('.value') ?? [])].map((one) =>
			(one.textContent ?? '')
				.replace(/[^\x20-\x7E]/g, '')
				.trim()
				.replace(/\s*[\d,]+$/, '')
		);
	}

	function headingsNow(): string[] {
		return [...(host?.querySelectorAll('.column > .asks > button') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);
	}

	it('lists the ages youngest first, whatever order the counts arrive in', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				const values =
					facet === 'age'
						? [
								{ value: '31', count: 9 },
								{ value: '24', count: 40 },
								{ value: '27', count: 3 }
							]
						: [];
				return { facet, values };
			}) as never
		);
		draw({ lead: ['age'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		expect(firstColumn()).toEqual(['24', '27', '31']);
	});

	it('leaves out a facet every row on the wall has one value of, and only that one', () => {
		draw({ lead: ['fav', 'loops'], fixed: ['loops'] });
		flushSync();

		expect(headingsNow()).toContain('Favorites');
		expect(headingsNow()).not.toContain('Loops');
	});
});

describe('a long column', () => {
	it('shows more by a press, says how many the next press adds, and folds back', async () => {
		const { api } = await import('$lib/api/client');
		const values = Array.from({ length: 13 }, (_, at) => ({ value: `v${at}`, count: 13 - at }));
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				return { facet, values: facet === 'tags' ? values : [] };
			}) as never
		);
		draw({ lead: ['tags'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		const column = () => host?.querySelector('.column');
		const rowsNow = () => column()?.querySelectorAll('.value .name').length;
		const presses = () =>
			[...(column()?.querySelectorAll('.show-more button') ?? [])].map((one) =>
				one.textContent?.trim()
			);
		expect([rowsNow(), presses()]).toEqual([5, ['Show 5 more']]);

		(column()?.querySelector('.show-more button') as HTMLButtonElement).click();
		flushSync();
		expect([rowsNow(), presses()]).toEqual([10, ['Show 3 more', 'Show fewer']]);

		(column()?.querySelector('.show-more button') as HTMLButtonElement).click();
		flushSync();
		expect([rowsNow(), presses()]).toEqual([13, ['Show fewer']]);

		(column()?.querySelector('.show-more button') as HTMLButtonElement).click();
		flushSync();
		expect([rowsNow(), presses()]).toEqual([5, ['Show 5 more']]);
	});
});

describe('a named-thing column of files', () => {
	it('leads with Has and No, counted among the five it shows', async () => {
		const { api } = await import('$lib/api/client');
		const values = [
			{ value: 'any', count: 2 },
			{ value: 'none', count: 9 },
			...Array.from({ length: 6 }, (_, at) => ({ value: `t${at}`, count: 1 }))
		];
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				return { facet, values: facet === 'tags' ? values : [] };
			}) as never
		);
		draw({ lead: ['tags'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		const column = host?.querySelector('.column');
		const said = [...(column?.querySelectorAll('.value .name') ?? [])].map(
			(one) => one.textContent
		);
		expect(said).toEqual(['Has Tags', 'No Tags', 't0', 't1', 't2']);
		expect(column?.querySelector('.show-more button')?.textContent).toContain('Show 3 more');
	});

	it('opens as many rows as a column with no Has and No, and steps as it does', async () => {
		const { api } = await import('$lib/api/client');
		const values = Array.from({ length: 28 }, (_, at) => ({ value: `v${at}`, count: 28 - at }));
		const heads = [
			{ value: 'none', count: 9 },
			{ value: 'any', count: 2 }
		];
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const facet = String(options?.query?.facet ?? '');
				if (facet === 'people') return { facet, values: [...heads, ...values] };
				return { facet, values: facet === 'in' ? values : [] };
			}) as never
		);
		draw({ lead: ['people', 'in'] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		const columns = () => [...(host?.querySelectorAll('.column') ?? [])].slice(0, 2);
		const rows = () => columns().map((one) => one.querySelectorAll('.value .name').length);
		const presses = () =>
			columns().map((one) =>
				[...one.querySelectorAll('.show-more button')].map((press) => press.textContent?.trim())
			);
		const more = () => {
			for (const one of columns())
				one.querySelector<HTMLButtonElement>('.show-more [data-step="more"]')?.click();
			flushSync();
		};

		expect(rows()).toEqual([5, 5]);
		expect(presses()).toEqual([['Show 5 more'], ['Show 5 more']]);
		more();
		expect(rows()).toEqual([10, 10]);
		more();
		expect(rows()).toEqual([20, 20]);
		expect(presses()).toEqual([
			['Show 10 more', 'Show fewer'],
			['Show 8 more', 'Show fewer']
		]);
		more();
		expect(rows()).toEqual([30, 28]);
	});

	async function drawPicked(facet: string, picked: string[], values: unknown[]) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const asked = String(options?.query?.facet ?? '');
				return { facet: asked, values: asked === facet ? values : [] };
			}) as never
		);
		draw({
			lead: [facet],
			stance: (column: string, value: string) =>
				column === facet && picked.includes(value) ? 'on' : 'off'
		});
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		return () =>
			[...(host?.querySelector('.column')?.querySelectorAll('.value .name') ?? [])].map(
				(one) => one.textContent
			);
	}

	const NINE = Array.from({ length: 9 }, (_, at) => ({ value: `t${at}`, count: 9 - at }));

	it('draws a picked value from past the five first, in place of the last one not picked', async () => {
		const rows = await drawPicked(
			'tags',
			['t2', 't7'],
			[{ value: 'any', count: 2 }, { value: 'none', count: 9 }, ...NINE]
		);
		expect(rows()).toEqual(['Has Tags', 'No Tags', 't7', 't0', 't2']);

		host?.querySelector<HTMLButtonElement>('.column .show-more [data-step="more"]')?.click();
		flushSync();
		expect(rows()).toEqual(['Has Tags', 'No Tags', ...NINE.slice(0, 8).map((one) => one.value)]);
	});

	it('leaves a value picked within the five where it is, and never draws a sixth', async () => {
		const within = await drawPicked('in', ['t0', 't4'], NINE);
		expect(within()).toEqual(['t0', 't1', 't2', 't3', 't4']);
		await unmount(drawn!);
		host?.remove();
		facetCounts.reset();

		const all = await drawPicked(
			'in',
			NINE.map((one) => one.value),
			NINE
		);
		expect(all()).toHaveLength(5);
	});

	it('keeps a ladder in its own order with a picked band shown', async () => {
		const bands = ['0s..<1m', '1m..<3m', '3m..<5m', '5m..<15m', '15m..<30m', '30m..<60m', '60m+'];
		const rows = await drawPicked(
			'duration',
			['60m+'],
			bands.map((value) => ({ value, count: 1 }))
		);
		expect(rows()).toEqual([
			'Under 1 minute',
			'1 to 3 minutes',
			'3 to 5 minutes',
			'5 to 15 minutes',
			'60 minutes or more'
		]);
	});
});

describe('how many of a column are chosen', () => {
	it('is said over the heading, on a line every column keeps', async () => {
		draw({ chosen: (facet: string) => (facet === 'media' ? ['video', 'gif'] : []) });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		const columns = [...(host?.querySelectorAll('.column') ?? [])];
		const lines = columns.map((one) => one.querySelector('.picked'));
		expect(lines.map((one) => one?.textContent?.trim()).filter(Boolean)).toEqual(['2 chosen']);
		for (const [at, line] of lines.entries()) {
			expect(line, 'a column keeps no line, so its heading stands higher').not.toBeNull();
			expect(line).toBe(columns[at].querySelector('.asks')!.firstElementChild);
		}
	});
});

describe('the Tags column of a wall of things', () => {
	async function column(
		subject: 'person' | 'site' | 'collection' | 'photo_set',
		facet: string,
		values: unknown[]
	) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation(
			byColumn(async (_path: string, options?: { query?: Record<string, unknown> }) => {
				const asked = String(options?.query?.facet ?? '');
				return { facet: asked, values: asked === facet ? values : [] };
			}) as never
		);
		draw({ subject, lead: [facet] });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		const first = host?.querySelector('.column');
		return [...(first?.querySelectorAll('.value .name') ?? [])].map((one) => one.textContent);
	}

	it.each(['person', 'site', 'collection', 'photo_set'] as const)(
		'leads with Has tags and No tags on the %s wall, counted among the five',
		async (subject) => {
			const values = [
				...Array.from({ length: 6 }, (_, at) => ({ value: `t${at}`, count: 20, label: `t${at}` })),
				{ value: 'none', count: 9 },
				{ value: 'any', count: 30 }
			];
			expect(await column(subject, 'tags', values)).toEqual([
				'Has Tags',
				'No Tags',
				't0',
				't1',
				't2'
			]);
		}
	);

	it('leaves Not enriched in its place, since only Tags leads with Has and No there', async () => {
		const values = [
			{ value: 'stashdb', count: 5 },
			{ value: 'none', count: 3 }
		];
		expect(await column('person', 'enriched', values)).toEqual([
			'Stash-box: StashDB',
			'Not enriched'
		]);
	});
});

describe('a search that holds all the filters it can', () => {
	const FULL = 'You can use up to 3 filters. Remove one to add another.';
	const REASON = 'This search has more than 3 filters, so remove some filters to search again.';

	async function drawHolding(carried: number, refused = false, extra = {}) {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation((async (
			_path: string,
			options?: { query?: Record<string, unknown> }
		) => ({
			most_filters: 3,
			columns: [options?.query?.facet ?? ''].flat().map((facet) => ({
				facet,
				values: refused
					? []
					: [
							{ value: 'harbour', count: 9 },
							{ value: 'cove', count: 4 }
						],
				problems: refused ? [{ field: '', value: '', reason: REASON, kind: 'too_many' }] : []
			}))
		})) as never);
		draw({
			lead: ['tags'],
			carried,
			stance: (_facet: string, value: string) => (value === 'harbour' ? 'in' : 'off'),
			...extra
		});
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}

	function row(name: string): HTMLButtonElement {
		const found = [...(host?.querySelectorAll<HTMLButtonElement>('.column .value') ?? [])].find(
			(one) => one.textContent?.includes(name)
		);
		expect(found, `no row ${name}`).toBeTruthy();
		return found!;
	}

	it('greys the rows that would add one, keeps the ticked ones, and says why above', async () => {
		const picked: string[] = [];
		await drawHolding(3, false, {
			onpick: (_facet: string, value: string) => picked.push(value)
		});
		expect(row('cove').disabled).toBe(true);
		row('cove').click();
		expect(row('harbour').disabled).toBe(false);
		row('harbour').click();
		expect(picked).toEqual(['harbour']);

		const line = host?.querySelector('.limit [role="status"]');
		expect(line?.textContent).toContain(FULL);
		const columns = host?.querySelector('.columns');
		expect(line!.compareDocumentPosition(columns!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	});

	it('offers every row again one filter below, and says nothing', async () => {
		await drawHolding(2);
		expect(row('cove').disabled).toBe(false);
		expect(host?.querySelector('.limit')).toBeNull();
	});

	it('greys an empty span of days, and never one that is set', async () => {
		const greyed = () =>
			(host?.querySelector('.column .line button.open') as HTMLButtonElement).disabled;
		await drawHolding(3, false, { lead: ['added'] });
		expect(greyed()).toBe(true);
		unmount(drawn!);
		host?.remove();
		await drawHolding(3, false, {
			lead: ['added'],
			query: { added: '2026-01-01..2026-01-05' }
		});
		expect(greyed()).toBe(false);
	});

	it.each([
		{ carried: 4, tells: 'the other columns' },
		{ carried: 1, tells: 'the other columns, before the words are counted' }
	])('calls an answered column empty in no refused search: $tells', async ({ carried }) => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation((async (
			_path: string,
			options?: { query?: Record<string, unknown> }
		) => ({
			most_filters: 3,
			columns: [options?.query?.facet ?? ''].flat().map((facet) => ({
				facet,
				values: [],
				problems:
					facet === 'tags' ? [] : [{ field: '', value: '', reason: REASON, kind: 'too_many' }]
			}))
		})) as never);
		draw({ lead: ['tags'], carried, query: { tags: 'a|b|c|d' } });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		expect(host?.querySelector('.limit')?.textContent?.trim()).toBe(REASON);
		expect(host?.textContent).not.toMatch(EMPTY);
	});

	it('says the search is full where every column shown was answered', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation((async (
			_path: string,
			options?: { query?: Record<string, unknown> }
		) => ({
			most_filters: 3,
			columns: [options?.query?.facet ?? ''].flat().map((facet) => ({
				facet,
				values: [],
				problems: []
			}))
		})) as never);
		draw({ lead: ['tags'], carried: 4 });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		expect(host?.querySelector('.limit')?.textContent).toContain(FULL);
		expect(host?.textContent).not.toMatch(EMPTY);
		unmount(drawn!);
		host?.remove();

		draw({ lead: ['tags'], carried: 3 });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		expect(host?.textContent).toMatch(EMPTY);
	});

	it('keeps the line for its sentence before it has one, on a wall of files alone', async () => {
		for (const [carried, extra, lines] of [
			[2, {}, 1],
			[3, {}, 1],
			[4, {}, 1],
			[0, { subject: 'person', lead: [] }, 0]
		] as const) {
			await drawHolding(carried, carried === 4, extra);
			expect(host?.querySelectorAll('.says')).toHaveLength(lines);
			unmount(drawn!);
			host?.remove();
		}
		drawn = undefined;
		expect(SOURCE).toMatch(/\.says \{[^}]*min-block-size: 1lh;[^}]*font: var\(--text-body-sm\);/);
		expect(SOURCE).toMatch(
			/\.limit :global\(\.problem\) \{[^}]*margin-block: 0;[^}]*padding-block: 0;/
		);
	});

	it('names the value that could not be read, once, on every wall', async () => {
		const { api } = await import('$lib/api/client');
		vi.mocked(api.get).mockImplementation((async (
			_path: string,
			options?: { query?: Record<string, unknown> }
		) => {
			const problems = [
				{ field: 'rating', value: '9', reason: 'a rating is one to five', kind: 'value' }
			];
			const columns = [options?.query?.facet ?? ''].flat();
			return {
				values: [],
				problems,
				columns: columns.map((facet) => ({ facet, values: [], problems }))
			};
		}) as never);
		for (const extra of [{ lead: ['tags', 'people'] }, { subject: 'person', lead: [] }]) {
			draw(extra);
			await new Promise((done) => setTimeout(done, 0));
			flushSync();
			const said = [...(host?.querySelectorAll('.says .problem') ?? [])].map((one) =>
				one.textContent?.trim()
			);
			expect(said).toEqual(["rating:9 couldn't be read: a rating is one to five."]);
			unmount(drawn!);
			host?.remove();
		}
		drawn = undefined;
	});

	it('stands its sentence at the foot where no line is kept for it', () => {
		const narrow = SOURCE.slice(
			SOURCE.indexOf(
				'@media (max-width: 900px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)'
			)
		);
		expect(narrow).toMatch(/\.says\.kept \{\s*order: 1;\s*inset-block: auto 0;/);
		expect(SOURCE).toMatch(/\.says\.below \{\s*order: 1;\s*inset-block: auto 0;/);
	});

	it("draws the server's sentence for a refused search, and calls no column empty", async () => {
		await drawHolding(4, true);
		expect(host?.querySelector('.limit')?.textContent?.trim()).toBe(REASON);
		expect(host?.textContent).not.toMatch(EMPTY);
		expect(host?.textContent).not.toContain("couldn't be loaded");
	});
});
