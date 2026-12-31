/* The files a merge moves, listed by name behind the count that says how many. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import MovingFiles from './MovingFiles.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

/** The files on each thing going, which the listing answers a page at a time. */
let on: Record<string, string[]>;
let drawn: Record<string, unknown> | null = null;

function served(field: string) {
	mocks.get.mockImplementation(async (_path: string, { query }: { query: never }) => {
		const { [field]: id, offset, limit } = query as Record<string, never>;
		const all = on[id];
		const items = all.slice(offset, offset + limit).map((name) => ({
			id: name,
			original_filename: name
		}));
		return { items, total: all.length };
	});
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 20; turn += 1) await tick();
	flushSync();
}

function draw(kind: 'person' | 'site' | 'song', total: number) {
	drawn = mount(MovingFiles, {
		target: document.body,
		props: { kind, ids: Object.keys(on), total }
	}) as Record<string, unknown>;
	flushSync();
}

async function press(text: string) {
	const found = [...document.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(text)
	);
	found!.click();
	await settle();
}

const names = () => [...document.querySelectorAll('li')].map((one) => one.textContent);
const said = () => document.body.textContent!.replace(/\s+/g, ' ').trim();

it('reads nothing until it is opened, then names the files of each thing going, each once', async () => {
	on = { p1: ['dune.jpg', 'reed.mp4'], p2: ['reed.mp4', 'tide.jpg'] };
	served('people');
	draw('person', 4);
	expect(mocks.get).not.toHaveBeenCalled();

	await press('Show each');
	expect(names()).toEqual(['dune.jpg', 'reed.mp4', 'tide.jpg']);
	expect(said()).toContain("1 more are counted more than once or can't show here");
	expect(
		mocks.get.mock.calls.map(([path, { query }]) => [path, query.people, query.offset])
	).toEqual([
		['/assets', 'p1', 0],
		['/assets', 'p2', 0]
	]);
});

it('goes on to the next page of one thing, and says nothing is missing where all are listed', async () => {
	on = { s1: Array.from({ length: 52 }, (_, at) => `song-${at}.mp3`) };
	served('songs');
	draw('song', 52);
	await press('Show each');
	for (let turn = 0; turn < 40 && names().length < 52; turn += 1) await press('more');
	expect(names()).toHaveLength(52);
	expect(mocks.get.mock.calls.map(([, { query }]) => query.offset)).toEqual([0, 50]);
	expect(said()).not.toContain('listed here');
});

it('reads past a page of files it already lists to the ones it does not', async () => {
	const shared = Array.from({ length: 60 }, (_, at) => `${at}.mp4`);
	on = { p1: shared, p2: [...shared, 'tide.jpg'] };
	served('people');
	draw('person', 121);
	await press('Show each');
	expect(names()).toHaveLength(5);
	for (const drawn of [10, 20, 40, 61]) {
		await press(' more');
		expect(names()).toHaveLength(drawn);
	}
	expect(names()).toContain('tide.jpg');
	expect(said()).toContain("are counted more than once or can't show here");
});

it('says files it was counted and not given', async () => {
	on = { t1: ['dune.jpg'] };
	served('sites');
	draw('site', 3);
	await press('Show each');
	expect(said()).toContain("2 more can't show here");
});

it('says the files could not be loaded, and reads them when opened again', async () => {
	on = { p1: ['dune.jpg'] };
	mocks.get.mockRejectedValueOnce(new Error('offline'));
	draw('person', 1);
	await press('Show each');
	expect(said()).toContain("Sift couldn't load the files. Try again.");

	served('people');
	await press('Show each');
	await press('Show each');
	expect(names()).toEqual(['dune.jpg']);
	expect(said()).not.toContain("couldn't be loaded");
});
