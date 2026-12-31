/*
 * The one dimension in the chooser that is not a dimension: a date span.
 *
 * Every other column is a list of values with counts, grouped by the server. A date is neither:
 * `added:` takes a range, and the panel draws a calendar and reads the answer out of the query it
 * was handed. The span-ness is declared once, and the fetch must read it too, or choosing the
 * column would ask the server to group files by a date, be refused with a 422 on every change, and
 * show nothing wrong, because the calendar never reads the answer.
 *
 * Driven through the component rather than a helper, because the fetch is what matters: a test of
 * the drawing alone would pass either way.
 */

import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import { vault } from '$lib/shell/vault.svelte';

const asked: string[] = [];
/** Which ROUTE each column was counted by. A facet belongs to a noun, and so does the route. */
const routes: string[] = [];

/*
 * A wall of files asks its columns together (`/assets/facets/columns`); the stand-ins below answer
 * each column as the one-column route would, so what they record is still one entry per column.
 */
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
				/*
				 * A real value with a distinctive count: a panel that draws nothing would satisfy "it
				 * did not say Counting..." without being right.
				 */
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
	/* The panel REMEMBERS which columns it is showing now, and jsdom's storage outlives a test. So
	   one test that changed them would decide what the next one opened on, and a passing check
	   could be asserting the columns another test had left behind. */
	localStorage.clear();
	/* The counts are held for the tab, so one test's answers would be the next one's. */
	facetCounts.reset();
});

/** The panel, on a screen asking nothing in particular. */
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

/** The component's own source, for the one assertion a layout-less environment cannot make. */
const WHOLE_FILE = readFileSync(
	join(dirname(fileURLToPath(import.meta.url)), 'FacetPanel.svelte'),
	'utf8'
);

/*
 * Comments stripped, so a note naming an expression can never satisfy (or fail) a check for that
 * expression in the code.
 */
const SOURCE = WHOLE_FILE.replace(/\/\*[\s\S]*?\*\//g, ' ')
	.replace(/<!--[\s\S]*?-->/g, ' ')
	.replace(/\/\/[^\n]*/g, ' ');

/** Where the dimensions are declared. See the span test below for why it is read as text. */
const DIMENSIONS = readFileSync(
	join(dirname(fileURLToPath(import.meta.url)), 'filter-types.ts'),
	'utf8'
);

/** The start of every sentence a column with nothing in it says (`emptyColumnSaid`). */
const EMPTY = /\bNo (files?|tags?) here |Nothing to filter by here/;

describe('what the panel asks the server for', () => {
	it("counts every column within the target's own narrowing, that column's own included", async () => {
		/* A theater cell that plays video and GIF offers no photographs in its Media column: its
		   kinds are not a pick the panel can take back, so `within` holds for every column, that
		   one's own included, beside a pick of the same name. */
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

		// The positive control. Without it a panel that asked for NOTHING would satisfy every
		// assertion below, and asking for nothing is one of the ways this can go wrong.
		expect(asked.length, 'the panel asked the server for nothing at all').toBeGreaterThan(0);
	});

	it('never asks it to group files by a date, once that column is on screen', async () => {
		/*
		 * Paged to, and that is the whole test. The panel opens on the first five dimensions and
		 * the date is near the end of the list, so a panel left alone never asks about it whatever
		 * the code does; the column must be brought on screen before "it was not asked about" means
		 * anything.
		 *
		 * Pressed until the column is actually drawn, not a fixed number of times: a press count
		 * keyed on the length of a list people add to stops reaching the column as the list grows.
		 * The drawing is what the control asserts.
		 */
		draw();
		const further = host!.querySelector('[aria-label="Show more filters"]') as HTMLElement;
		expect(further, 'the panel draws no way to reach the later columns').not.toBeNull();

		/* The span column is the one that draws a calendar instead of a list to tick, and `.when` is
		   the panel's own wrapper around it, so this asks what the panel DREW rather than what it
		   was told to show. Bounded well past the length of the list, because a pager that has stopped
		   moving must end the test rather than hang it. */
		const dateColumnShowing = () => host!.querySelector('.when') !== null;
		for (let press = 0; press < 40 && !dateColumnShowing(); press += 1) {
			further.click();
			flushSync();
		}
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));

		// The column really is showing now, or the assertion after it is over an empty set again.
		expect(
			dateColumnShowing(),
			'the date column was never paged to, so the check below is empty'
		).toBe(true);
		/* Paged past at speed, the pages between are never asked (one batch out, the newest next). */
		const firstFive = ['media', 'tags', 'people', 'in', 'rating'];
		expect(
			asked.some((key) => !firstFive.includes(key)),
			'the later columns were never reached'
		).toBe(true);
		expect(asked, 'the server has no such dimension and answers 422').not.toContain('added');
	});

	it('and it still asks about real dimensions, so the refusal is specific', async () => {
		// The other half of the assertion above. A panel that asked for nothing, or that had lost the
		// column entirely, would also never ask about a date.
		draw();
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toContain('media');
		expect(asked).toContain('tags');
	});

	it('the column is still offered, and says once that it is a span', () => {
		/*
		 * Read from the file, and only this one is. The chooser is a headless-library dropdown that
		 * positions its list against its trigger, which needs a layout this environment lacks, so
		 * the column cannot be switched to here and whether the calendar draws is answered in the
		 * browser suite. What is answered here is that the entry exists and that span-ness is
		 * declared once, in the list the fetch reads.
		 */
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
		/*
		 * Pointing at Filter must not flash "Counting..." on every hover. The panel is unmounted
		 * when the menu shuts (a hidden copy would sit in the tab order), so without the cache each
		 * reopen would re-fetch counts it had just thrown away.
		 *
		 * It asserts the presence of the values drawn, not the absence of "Counting...": that flag
		 * is raised inside the async body a frame later, so its absence proves nothing. With no
		 * promise awaited between mounting and reading, a cached answer (applied in the effect
		 * body) is on screen at `flushSync`, and a fetched one cannot be.
		 */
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
		/*
		 * The half of the cache key that is not an optimisation. Counts taken while hidden items were
		 * showing include them, so a key that ignored the vault would draw those numbers for a moment
		 * after somebody locked it, which is the one thing locking it is for.
		 */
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

/*
 * The columns somebody chose, kept.
 *
 * The panel is unmounted whenever the menu shuts, so without a note every column swapped in would
 * be thrown away the moment it closed: it would open on the same first five every single time, with
 * nothing on screen to suggest the choice had not been kept.
 *
 * Driven through the STORED NOTE rather than through the chooser, because picking a dimension means
 * opening a `bits-ui` Select, which cannot be driven in jsdom at all: opening it needs a synthetic
 * keydown and choosing an item does not fire `onValueChange` through a click. What is provable here
 * is that the panel reads a note, refuses a bad one, and writes what it ends up showing.
 */
describe('the columns somebody chose', () => {
	/* PER NOUN. One note for every wall would be wrong on whichever wall was not the last one
	   visited (a person's columns and a file's share not one key) and the validation would then
	   drop every entry and quietly write the app's own five down as the person's choice. */
	const KEY = 'sift.filters.columns.asset';

	it('opens on what was remembered rather than on the first five', async () => {
		localStorage.setItem(KEY, 'vcodec,acodec,rating,viewed,duration');
		draw();
		await Promise.resolve();
		await Promise.resolve();

		// The panel asks the server about exactly the columns it is showing, so what it ASKED is
		// what it opened on, which is readable here where the column headings are not.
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
		/* A note written by an older build. Silently trusting it would leave the panel with four
		   columns and a hole, or asking the server about a dimension it refuses. */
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
	/*
	 * The box and the "View n more" are two halves of one question and answer to the same number,
	 * the cut, so no column admits it is hiding values while offering only a control that unrolls
	 * them all.
	 *
	 * The api mock above answers every column with one value, so the count is set per test by
	 * replacing what it returns.
	 */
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
		/* As many turns as the counts take to land. */
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		/* A box that asks the server (Folder, Tags, People) is offered whatever its list holds. */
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
		// Five is the cut, so five is all of them: there is nothing hidden and nothing to filter to.
		expect(await boxesAfter(5)).toEqual({ boxes: 0, more: 0 });
	});

	it('offers a box the moment it starts hiding one', async () => {
		/*
		 * Six, not thirteen: a column with more rows than it shows must offer a box, not only "View
		 * 1 more".
		 */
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
	/* The list holds the folders with files of their own; a folder holding only folders is in no
	   list the browser has, so typing must ask the server over every folder. */
	/** The broad text's answer, out until a test lets it land. */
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

	/** The rows by name, once they are `expected`. */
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
		/* Until the answer lands, the list held is filtered here. */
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

		/* The column empties under the text: the box stays for it, and goes once it is cleared. */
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

		/* The library moved, which asks again just as a pick does. */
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
		/* Keys a little apart, as a person types them. */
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
	/* A person or a set ranked below the values held is found by typing, named as the column
	   names it; a column of a few fixed values filters what it holds. */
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
		// A country is searched by the codes its typed name finds (`CODED`), on People alone.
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
	/*
	 * Two columns are bands (Duration and File size), because no two files share a duration or a
	 * size, so a column over the raw value would be a column of ones.
	 *
	 * Rows come back ordered by file count, right for a list of tags and wrong for a ladder: "15 to
	 * 30 minutes" above "Under 1 minute" has to be read twice.
	 *
	 * The order is all being a ladder changes: a banded column still has the cut, the fold and the
	 * box like the four beside it, and with the rows in ladder order the fold takes the tail, in a
	 * known place.
	 */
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
		/* As many turns as the counts take to land. */
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
	}

	/** What the first column's rows say, in the order they are drawn. */
	function rows(): string[] {
		const column = host?.querySelector('.column');
		return [...(column?.querySelectorAll('.value') ?? [])].map((one) =>
			(one.textContent ?? '').replace(/[^\x20-\x7E]/g, '').trim()
		);
	}

	/** Press the column's own "View n more" and settle. */
	function unfold() {
		const more = host?.querySelector('.column .show-more button') as HTMLElement | null;
		more?.click();
		flushSync();
	}

	/** Type into the column's own filter box and settle. */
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
		/*
		 * This column has the type-to-filter box and the see-more fold like every other. What folds
		 * is the end of the ladder, because the rows are in ladder order before the cut is taken.
		 */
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
		/* A band is stored `1m..<3m` and read "1 to 3 minutes". Matching the stored form alone made
		   the box useless on the one column it was just given to: everything a person can see to
		   type matches nothing. Both forms match, so knowing the filter's grammar still works. */
		await drawDurationAnswering(SHUFFLED);

		narrowTo('minutes');
		/* Five, and "Under 1 minute" is not among them: it says minute, singular. Still in ladder
		   order, and still cut at five like any other column. */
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
			/* Every rating holds one file, so the counts order nothing. */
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
		/* A client one release behind the server would otherwise DROP a row: a band this table does
		   not know is still a real row of a real library, and the person can still click it. */
		await drawDurationAnswering([{ value: '2h+', count: 3 }, ...SHUFFLED]);
		unfold();

		expect(rows()).toHaveLength(8);
		expect(rows()[7]).toContain('2h+');
	});
});

describe('the columns an EDIT opens on', () => {
	/*
	 * Editing a kept filter takes over the screen, and the panel opens on whatever five columns were
	 * last chosen. A filter about people, ratings and durations could therefore open on five columns
	 * it touches none of, which reads as a filter holding nothing at all.
	 *
	 * So the caller hands in the dimensions the filter NAMES and they come first. What is worth
	 * pinning is that they lead, that everything else keeps its own order behind them, and the two
	 * things easy to break here: the pager still works, and the person's own arrangement is not
	 * overwritten by the app's.
	 */
	/* The trigger's text carries the chevron's own ligature, which is not a space and does not trim.
	   Anything outside plain ASCII is dropped before comparing. */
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
		/*
		 * A sort by "is it in the lead" would put them first and say nothing about the rest. Paging
		 * past the filter's own columns has to land on the ordinary next five, not a reshuffle.
		 */
		draw({ lead: ['rating'] });
		flushSync();

		expect(headings()).toEqual(['Rating', 'Media type', 'Tags', 'People', 'Folder']);
	});

	it('still pages', async () => {
		/* A prop with a DEFAULT is a fresh value on every read, so an effect reading `lead` directly
		   would re-run whenever any prop changed, and this one resets the page. Pressing forward
		   would move the columns and they would be put straight back. */
		draw({ lead: ['rating'] });
		// NO `flushSync` before the press, deliberately. Effects run after the component mounts, so the
		// real ordering is: drawn, pressed, effect. Flushed first, the seeding has already happened and
		// the test cannot see an effect that undoes a press, which is exactly the fault.
		const further = host!.querySelector('[aria-label="Show more filters"]') as HTMLElement;
		further.click();
		flushSync();

		expect(headings()[0]).not.toBe('Rating');
	});

	it("does not write the app's own choice down as the person's", async () => {
		/* The remembered columns are a preference somebody set. An edit borrows the panel for a moment
		   and must give it back: recorded, the arrangement would be lost to a filter they opened
		   once. */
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

/*
 * The panel's shape is a property of the noun. A wall of people offers the person columns wherever
 * it is drawn (the People page, a site's People tab, a tag's People tab), and a wall of files
 * offers the file columns.
 *
 * Driven through what the panel asks the server rather than the headings, for the reason the column
 * tests give above: a heading is a `bits-ui` trigger and this environment has no layout. What it
 * asked is the same fact where jsdom can read it.
 */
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
		// `kind` is not a Sites wall column, on either side: almost no site record carries one, so
		// it would be a single row reading "Site" over the whole wall.
		expect(asked).toEqual(['parent', 'tags', 'enriched', 'usernames', 'cover']);
	});

	it('remembers a choice of columns PER NOUN', async () => {
		/* One note for every wall is a note that is wrong on whichever wall was not the last one
		   visited: not one key is shared between the two lists, so every entry would be dropped as
		   unknown and the panel would open on the app's own five while claiming to remember. */
		localStorage.setItem('sift.filters.columns.asset', 'vcodec,acodec,media,tags,people');
		localStorage.setItem('sift.filters.columns.person', 'age,tags,enriched,cover,gender');
		draw({ subject: 'person' });
		await Promise.resolve();
		await Promise.resolve();

		expect(asked).toEqual(['age', 'tags', 'enriched', 'cover', 'gender']);
	});

	it('moves the old note, which was the file wall s, rather than dropping it', async () => {
		/* The file wall's note under the older key, `sift.filters.columns`, has no noun on it. Left
		   where it is, it is a key nothing reads: somebody's arrangement, quietly reset. */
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
	/** Answer every column with exactly these values. */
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
		/* The field is `count`, not `files`: a wall of people counts people. A panel reading `files`
		   would draw an empty space where every number should be. */
		await answering([{ value: 'video', count: 4242 }]);
		draw();
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.textContent).toContain((4242).toLocaleString());
	});

	it('groups a count the way every count on screen is written', async () => {
		/* "25000" beside a wall header reading "8,000 files" would be a raw number where every other
		   count goes through the one formatter (`counted`, `$lib/entity/entity-counts`). */
		await answering([{ value: 'image', count: 25000 }]);
		draw();
		await Promise.resolve();
		await Promise.resolve();
		await new Promise((settle) => setTimeout(settle, 0));
		flushSync();

		expect(host!.querySelector('.files')?.textContent).toBe('25,000');
	});

	it('names a kind of file in the Media column with the noun the screen uses', async () => {
		/* The value is the query word (`gif`) and the row reads as the screen says it. */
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
		/* A tag facet on a wall of people counts by tag ID, because two tags may share a name. The
		   route sends the name in `label` so that nothing here has to go and look it up. */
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
		/* Never hidden. A panel that dropped its empty columns would have a different shape on every
		   page, so the column somebody filters by every day would move under their hand. */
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
				/* Text just typed was refused by nobody yet. */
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

/*
 * Pointing at the columns says what they will filter. On Theater the panel edits whichever cells
 * the wall is addressing; the panel spreads whatever the screen hands it over the whole block of
 * columns, gaps included, so moving between columns does not blink the wash off. The handlers are
 * Theater's and tested there.
 */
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
	/* The text of each drawn row of the first column, without its glyph ligatures and its count. */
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
		/* One row per year, and a ladder reads upwards: "31" above "24" because more files are under
		   it is a column somebody has to read twice. */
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
		/* As many turns as the counts take to land. */
		await new Promise((done) => setTimeout(done, 0));
		flushSync();

		expect(firstColumn()).toEqual(['24', '27', '31']);
	});

	it('leaves out a facet every row on the wall has one value of, and only that one', () => {
		/* The Loops wall is the files with a Loop: a Loops column there is one row saying so. */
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
		/* As many turns as the counts take to land. */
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
		// What is left, the two above the values counted: 30 rows against 28.
		expect(presses()).toEqual([
			['Show 10 more', 'Show fewer'],
			['Show 8 more', 'Show fewer']
		]);
		more();
		expect(rows()).toEqual([30, 28]);
	});

	/** The first column, over nine values and whatever is picked, as its names are drawn. */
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

		// Once the list is long enough to hold it, it stands where its count puts it.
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
		/* As many turns as the counts take to land. */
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

	/** The panel with three the most, `carried` filters held and the first tag ticked. */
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
		/** Whether the calendar's own button is greyed. */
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

	/* A chosen column is counted without its own filters, so its read is under the most, is answered,
	   and can hold nothing, while every other column's is refused. */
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

		/* Full and not over: the search is counted, so an empty column is an empty one. */
		draw({ lead: ['tags'], carried: 3 });
		await new Promise((done) => setTimeout(done, 0));
		flushSync();
		expect(host?.textContent).toMatch(EMPTY);
	});

	/* The line is there from the start, or the last tick would push its own row off the pointer. */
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

	/* The wall says it too, but under a tall panel. */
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

	/* Several lines above the rows would push the one just ticked off the finger. */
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
