import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ filed: vi.fn(), takeBack: vi.fn(), decided: vi.fn() }));

vi.mock('$lib/search/suggestions.svelte', () => ({
	filedWithoutAsking: mocks.filed,
	takeBackFolder: mocks.takeBack
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: mocks.decided }));

import FiledPanel from './FiledPanel.svelte';

function folder(at: number, over: Record<string, unknown> = {}) {
	return {
		person_id: 'p-1',
		person: 'Neve Arbogast',
		folder_id: `f-${at}`,
		folder: `Beach ${at}`,
		path: `Pictures/Beach ${at}`,
		files: 3,
		person_files: 3,
		art: null,
		cover_asset_id: null,
		cover_upload_id: null,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	mocks.filed.mockResolvedValue([]);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	host?.remove();
});

async function draw(): Promise<void> {
	drawn = mount(FiledPanel, { target: host }) as Record<string, unknown>;
	flushSync();
	await tick();
	await tick();
	flushSync();
}

function rows(): string[] {
	return [...host.querySelectorAll('.path')].map((one) => one.textContent?.trim() ?? '');
}

function toggle(): HTMLButtonElement | null {
	return host.querySelector<HTMLButtonElement>('.show-more button');
}

it('lists a first five folders, and the next few a press', async () => {
	mocks.filed.mockResolvedValue(Array.from({ length: 9 }, (_one, at) => folder(at)));

	await draw();

	expect(rows()).toHaveLength(5);
	expect(toggle()?.textContent?.trim()).toBe('Show 4 more');

	toggle()?.click();
	flushSync();

	expect(rows()).toHaveLength(9);
	expect(toggle()?.textContent?.trim()).toBe('Show fewer');
});

it('leaves a short list open, with no control at all', async () => {
	mocks.filed.mockResolvedValue(Array.from({ length: 4 }, (_one, at) => folder(at)));

	await draw();

	expect(rows()).toHaveLength(4);
	expect(toggle()).toBeNull();
});

it('counts a file once where a folder and its own subfolder are both on the card', async () => {
	mocks.filed.mockResolvedValue([
		folder(1, { files: 596, person_files: 596 }),
		folder(2, { files: 108, person_files: 596, path: 'Pictures/Beach 1/Beach 2' })
	]);

	await draw();

	const tally = host.querySelector('.tally')?.textContent?.replace(/\s+/g, ' ');
	expect(tally).toContain('2 folders');
	expect(tally).toContain('596 files');
	expect(tally).not.toContain('704');
});

it('says the folders and the files a person was filed for', async () => {
	mocks.filed.mockResolvedValue(
		Array.from({ length: 6 }, (_one, at) => folder(at, { person_files: 18 }))
	);

	await draw();

	expect(host.querySelector('.tally')?.textContent?.replace(/\s+/g, ' ')).toContain('6 folders');
	expect(host.querySelector('.tally')?.textContent?.replace(/\s+/g, ' ')).toContain('18 files');
});

it('counts no folder where there is one, since the row under it names it', async () => {
	mocks.filed.mockResolvedValue([folder(1, { files: 3 })]);
	await draw();

	const tally = host.querySelector('.tally')?.textContent?.replace(/\s+/g, ' ');
	expect(tally).toContain('3 files');
	expect(tally).not.toContain('folder');
});

it("links each row's count to the person's page, narrowed to that folder's filings", async () => {
	mocks.filed.mockResolvedValue([folder(1, { files: 7007 })]);

	await draw();

	const count = host.querySelector<HTMLAnchorElement>('a.count');
	expect(count).not.toBeNull();
	const href = new URL(count?.getAttribute('href') ?? '', 'http://localhost');
	expect(href.pathname).toBe('/people/p-1');
	expect(href.searchParams.get('in')).toBe('Pictures/Beach 1');
	expect(href.searchParams.get('enriched')).toBe('folder');
	expect(count?.textContent?.trim()).toBe(`${(7007).toLocaleString()} files`);
});

it('names a library folder itself by its own name, since its path is empty', async () => {
	mocks.filed.mockResolvedValue([folder(1, { path: '', folder: 'Library One' })]);

	await draw();

	const href = new URL(
		host.querySelector('a.count')?.getAttribute('href') ?? '',
		'http://localhost'
	);
	expect(href.searchParams.get('in')).toBe('Library One');
});

it("addresses the portrait by the person's chosen moment", async () => {
	mocks.filed.mockResolvedValue([
		folder(1, { cover_asset_id: 'a1', cover_at_ms: 900, art: 'stamp' })
	]);
	await draw();
	expect(host.querySelector('.portrait img')?.getAttribute('src')).toBe(
		'/api/people/p-1/cover?v=stamp.a1.900'
	);
});

it("takes a row's folder back from its person and offers the Undo", async () => {
	mocks.filed.mockResolvedValue([folder(1), folder(2)]);
	mocks.takeBack.mockResolvedValue({ files: 3, decision_id: 'd-1' });

	await draw();

	const presses = [...host.querySelectorAll<HTMLButtonElement>('button')].filter((one) =>
		one.textContent?.includes('Undo')
	);
	expect(presses).toHaveLength(2);
	expect(presses[1].getAttribute('aria-label')).toBe(
		'Undo adding Pictures/Beach 2 to Neve Arbogast'
	);
	presses[1].click();
	await tick();
	await tick();

	expect(mocks.takeBack).toHaveBeenCalledWith('f-2', 'p-1');
	expect(mocks.decided).toHaveBeenCalledWith(
		['Removed 3 files from ', { text: 'Neve Arbogast', kind: 'person', id: 'p-1' }],
		'd-1',
		expect.anything()
	);
});
