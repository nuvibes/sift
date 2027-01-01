import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	all: [] as FieldDescription[],
	search: vi.fn(),
	link: vi.fn(),
	linksOf: vi.fn(),
	refresh: vi.fn(),
	forgetLink: vi.fn(),
	post: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn().mockResolvedValue({ boxes: [] }), post: mocks.post }
}));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(): FieldDescription[] {
			return mocks.all;
		}
	}
	return { ...real, fields: new Standing() };
});

vi.mock('$lib/entity/enrich.svelte', async (importActual) => ({
	chooserPicture: (await importActual<typeof import('$lib/entity/enrich.svelte')>()).chooserPicture,
	search: mocks.search,
	link: mocks.link,
	linksOf: mocks.linksOf,
	refresh: mocks.refresh,
	forgetLink: mocks.forgetLink,
	problemFrom: () => 'That did not work.'
}));

import LinkToStashBox from './LinkToStashBox.svelte';

function field(over: Partial<FieldDescription> = {}): FieldDescription {
	return {
		key: 'birth_date',
		subject: 'person',
		label: 'Birthdate',
		kind: 'date',
		shown: 'record',
		group: 'record',
		editable: true,
		links_to: null,
		help: null,
		imported: false,
		suggests: null,
		entry: null,
		ordered: false,
		...over
	};
}

function answer(fields: Record<string, unknown>): Record<string, unknown> {
	return {
		box_id: 'box-1',
		box_name: 'StashDB',
		fetched_at: 1,
		fresh: true,
		problem: null,
		records: [
			{
				source_id: 'box-1',
				source_name: 'StashDB',
				remote_id: 'remote-1',
				subject: 'person',
				name: 'Their Name',
				disambiguation: null,
				image_url: null,
				file_count: 3,
				fields,
				confidence: 0.5
			}
		]
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

beforeEach(() => {
	vi.clearAllMocks();
	mocks.all = [];
	mocks.linksOf.mockResolvedValue([]);
	mocks.link.mockResolvedValue({});
	mocks.post.mockResolvedValue({ fields: 0 });
});

function draw(values: Record<string, unknown>): void {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(LinkToStashBox, {
		target: host,
		props: {
			open: true,
			subject: 'person' as const,
			id: 'person-1',
			name: 'Jane Doe',
			values
		}
	}) as Record<string, unknown>;
	flushSync();
}

function takenKeys(): string[] | null {
	const call = mocks.post.mock.calls.find((one) => String(one[0]).endsWith('/take'));
	return call ? ((call[1] as { body: { keys: string[] } }).body.keys ?? []) : null;
}

async function pick(): Promise<void> {
	const look = [...document.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === 'Search'
	);
	look?.click();
	await tick();
	await Promise.resolve();
	flushSync();
	await tick();
	const candidate = document.querySelector<HTMLButtonElement>('.found > li button');
	candidate?.click();
	flushSync();
	await tick();
}

async function keep(): Promise<void> {
	[...document.querySelectorAll('button')]
		.find((one) => one.textContent?.includes('Use selected details'))
		?.click();
	for (let turn = 0; turn < 8; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
	await tick();
}

function rows(): { label: string; ticked: boolean; conflict: boolean }[] {
	return [...document.querySelectorAll('.rows > li')].map((li) => ({
		label: li.querySelector('button.box')?.getAttribute('aria-label') ?? '',
		ticked: li.querySelector('button.box')?.classList.contains('on') ?? false,
		conflict: li.classList.contains('conflict')
	}));
}

it('leaves a field Sift already holds UNTICKED, and ticks one it does not', async () => {
	mocks.all = [field(), field({ key: 'country', label: 'Nationality', kind: 'country' })];
	mocks.search.mockResolvedValue([answer({ birth_date: '1984-12-31', country: 'UA' })]);
	draw({ birth_date: '1991-07-09' });

	await pick();

	expect(rows()).toEqual([
		{ label: 'Replace Birthdate with StashDB', ticked: false, conflict: true },
		{ label: 'Fill in Nationality from StashDB', ticked: true, conflict: false }
	]);
});

it('sends only the ticked KEYS to the take route, never the values, wherever it is opened', async () => {
	mocks.all = [field(), field({ key: 'country', label: 'Nationality', kind: 'country' })];
	mocks.search.mockResolvedValue([answer({ birth_date: '1984-12-31', country: 'UA' })]);
	draw({ birth_date: '1991-07-09' });
	await pick();

	await keep();

	expect(mocks.link).toHaveBeenCalledWith('person', 'person-1', 'box-1', 'remote-1');
	expect(mocks.post).toHaveBeenCalledTimes(1);
	expect(mocks.post).toHaveBeenCalledWith('/stash-boxes/links/person/person-1/box-1/take', {
		body: { keys: ['country'] }
	});
});

it('a list Sift already holds starts unticked, and ticking it sends the key to be merged', async () => {
	mocks.all = [field({ key: 'aliases', label: 'Aliases', kind: 'names' })];
	mocks.search.mockResolvedValue([answer({ aliases: ['jane doe', 'Janie'] })]);
	draw({ aliases: ['Jane Doe', 'JD'] });
	await pick();

	document.querySelector<HTMLButtonElement>('.rows > li button.box')?.click();
	flushSync();
	await keep();

	expect(takenKeys()).toEqual(['aliases']);
});

it('draws the list as it would stand once taken: what Sift holds, then what is new, each once', async () => {
	mocks.all = [field({ key: 'aliases', label: 'Aliases', kind: 'names' })];
	mocks.search.mockResolvedValue([answer({ aliases: ['jane doe', 'Janie'] })]);
	draw({ aliases: ['Jane Doe', 'JD'] });
	await pick();

	const taken = [...document.querySelectorAll('.rows .theirs .value li')];
	expect(taken.map((one) => one.textContent?.trim())).toEqual(['Jane Doe', 'JD', 'Janie']);
});

it('writes NOTHING to the subject when the link cannot be kept', async () => {
	mocks.all = [field({ key: 'country', label: 'Nationality', kind: 'country' })];
	mocks.search.mockResolvedValue([answer({ country: 'UA' })]);
	mocks.link.mockRejectedValue(new Error('that box did not answer'));
	draw({});
	await pick();

	await keep();

	expect(takenKeys()).toBeNull();
	expect(document.querySelector('.stash-look')).not.toBeNull();
});

it('shows what is already linked, with a way to ask again and to forget', async () => {
	mocks.all = [field()];
	mocks.linksOf.mockResolvedValue([
		{
			box_id: 'box-1',
			box_name: 'StashDB',
			remote_id: 'remote-1',
			fetched_at: 1_600_000_000,
			record: { name: 'Their Name' }
		}
	]);
	draw({});
	await tick();
	await Promise.resolve();
	flushSync();

	const row = document.querySelector('.linked > li');
	expect(row?.textContent).toContain('StashDB');
	expect(row?.textContent).toContain('Their Name');
	const buttons = [...(row?.querySelectorAll('button') ?? [])].map((one) =>
		(one.querySelector('.label') ?? one).textContent?.trim()
	);
	expect(buttons).toEqual(['Ask again', 'Remove']);
});

it('ticks every row from one box, clears them all again, and reads half-ticked in between', async () => {
	mocks.all = [field(), field({ key: 'country', label: 'Nationality', kind: 'country' })];
	mocks.search.mockResolvedValue([answer({ birth_date: '1984-12-31', country: 'UA' })]);
	draw({ birth_date: '1991-07-09' });
	await pick();

	const all = document.querySelector<HTMLButtonElement>('.take-all button.box');
	expect(all?.getAttribute('aria-label')).toBe('Use everything from StashDB');
	expect(all?.className).toContain('partly');

	all?.click();
	flushSync();
	expect(rows().map((one) => one.ticked)).toEqual([true, true]);
	expect(document.querySelector('.take-all button.box')?.className).toContain('on');

	document.querySelector<HTMLButtonElement>('.take-all button.box')?.click();
	flushSync();
	expect(rows().map((one) => one.ticked)).toEqual([false, false]);
	const cleared = document.querySelector('.take-all button.box')?.className ?? '';
	expect(cleared).not.toContain('on');
	expect(cleared).not.toContain('partly');
});

it('ticks each of their usernames alone, and sends only the ones kept', async () => {
	mocks.all = [field({ key: 'accounts', label: 'Usernames', kind: 'accounts', editable: false })];
	mocks.search.mockResolvedValue([
		answer({
			accounts: [
				{ site: 'SiteOne', handle: 'first_handle', url: 'https://one.example/first_handle' },
				{ site: 'SiteTwo', handle: 'second_handle', url: 'https://two.example/second_handle' }
			]
		})
	]);
	draw({});
	await pick();

	const boxes = () => [...document.querySelectorAll<HTMLButtonElement>('.addresses button.box')];
	expect(boxes().map((one) => one.getAttribute('aria-label'))).toEqual([
		'Add first_handle on SiteOne from StashDB',
		'Add second_handle on SiteTwo from StashDB'
	]);
	expect(boxes().every((one) => one.classList.contains('on'))).toBe(true);

	boxes()[1].click();
	flushSync();
	await keep();

	expect(mocks.post).toHaveBeenCalledWith('/stash-boxes/links/person/person-1/box-1/take', {
		body: { keys: [], accounts: [{ site: 'SiteOne', handle: 'first_handle' }] }
	});
});
