// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Duplicates tab's presses, through its real store: what each sends, what a page confirm says
 * came back, the filter, and the way to a chain's own screen. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	at: { url: new URL('http://sift.test/organize/duplicates') },
	goto: vi.fn(),
	changed: vi.fn(),
	opened: vi.fn()
}));
vi.mock('$app/state', () => ({
	page: {
		params: {},
		get url() {
			return mocks.at.url;
		},
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({ goto: mocks.goto, pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/organize/organize.svelte', () => ({ answered: { changed: mocks.changed } }));
vi.mock('$lib/player/asset-view', async (original) => ({
	...(await original<Record<string, unknown>>()),
	openAsset: mocks.opened
}));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { taskList } from '$lib/jobs/tasks.svelte';
import { formatBytes } from '$lib/settings-ui/maintenance-state.svelte';
import DuplicatesPanel from './DuplicatesPanel.svelte';

const file = (id: string, over: object = {}) => ({
	id,
	original_filename: `${id}.mp4`,
	media_type: 'video',
	size_bytes: 1000,
	concealed: false,
	where: null,
	...over
});
const group = (first: string, over: object = {}) => ({
	method: 'phash',
	files: [file(first), file(`${first}-copy`)],
	keeper: first,
	too_big: false,
	distance: 2,
	...over
});

let queue: Record<string, unknown>;
let carry: { groups: number; files: number };
let answer: object;

beforeEach(() => {
	mocks.at.url = new URL('http://sift.test/organize/duplicates');
	for (const one of [mocks.goto, mocks.changed, mocks.opened]) one.mockReset();
	queue = {
		groups: [group('a'), group('b')],
		total: 2,
		offset: 0,
		needs_you: 1,
		matching: 2,
		pending_total: 2,
		level: 'medium',
		rule: 'larger',
		rules: [{ key: 'larger', label: 'Larger file' }],
		levels: [{ key: 'medium', label: 'Medium' }]
	};
	carry = { groups: 0, files: 0 };
	answer = { settled: 2, removed: 2, refused: 0, unknown: 0 };
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/dedup/groups'
			? queue
			: path.startsWith('/dedup/carry')
				? carry
				: { items: [] }) as never);
	vi.spyOn(api, 'post').mockImplementation((async () => answer) as never);
	vi.spyOn(taskList, 'run').mockResolvedValue(undefined as never);
});

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 14; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(DuplicatesPanel, { target: host });
	await settle();
}

async function press(label: string, within: ParentNode = document): Promise<void> {
	const found = [...within.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === label || words(one) === label
	);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	flushSync();
	await settle();
}

const dialog = () => document.querySelector('[role="alertdialog"], [role="dialog"]')!;
const sent = () => vi.mocked(api.post).mock.calls;

it('says on each group what goes and what that frees', async () => {
	queue.groups = [
		group('a', { files: [file('a', { size_bytes: 9000 }), file('a-copy', { size_bytes: 3000 })] })
	];
	await draw();
	expect(words(host)).toContain(`2 files, 1 would be deleted, frees ${formatBytes(3000)}`);
});

describe('confirming the page', () => {
	it('sends every group with the file marked in it, the override included', async () => {
		await draw();
		await press('Keep a-copy.mp4 instead');
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(sent()).toEqual([
			[
				'/dedup/groups/confirm',
				{
					body: {
						groups: [
							{ ids: ['a', 'a-copy'], keep: 'a-copy' },
							{ ids: ['b', 'b-copy'], keep: 'b' }
						]
					}
				}
			]
		]);
		expect(mocks.changed).toHaveBeenCalled();
	});

	it('says which files the disk kept and which groups had moved', async () => {
		answer = { settled: 1, removed: 0, refused: 2, unknown: 1 };
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(words(host)).toContain("2 files couldn't be deleted. The folder may be read-only.");
		expect(words(host)).toContain('1 group had already changed and were left alone.');
	});

	it('says why it was refused', async () => {
		await draw();
		vi.mocked(api.post).mockRejectedValue(new ApiError(409, 'no', 'Another delete is running'));
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(words(host)).toContain('Another delete is running');
	});
});

describe('Keep all', () => {
	it('settles that group alone, and reads the page again', async () => {
		await draw();
		const reads = vi.mocked(api.get).mock.calls.filter(([path]) => path === '/dedup/groups').length;
		await press('Keep all', host.querySelector('#group-phash\\:b')!);
		expect(words(dialog())).toContain('Keep all 2 files?');
		await press('Keep all', dialog());
		expect(sent()).toEqual([
			['/dedup/groups/dismiss', { body: { groups: [{ ids: ['b', 'b-copy'], keep: 'b' }] } }]
		]);
		expect(vi.mocked(api.get).mock.calls.filter(([path]) => path === '/dedup/groups').length).toBe(
			reads + 1
		);
	});
});

describe('Copy details', () => {
	it('is asked first, then tells every duplicate and recounts', async () => {
		carry = { groups: 1, files: 3 };
		await draw();
		expect(words(host)).toContain('3 duplicates can take the details of an identical copy.');
		await press('Copy details');
		expect(sent()).toEqual([]);
		carry = { groups: 0, files: 0 };
		await press('Copy details', dialog());
		expect(sent()).toEqual([['/dedup/carry/all']]);
		expect(words(host)).not.toContain('can take the details');
	});
});

describe('the filter to the ones that need you', () => {
	it('is a new address, and back again', async () => {
		await draw();
		await press('Show groups that need your input');
		expect(mocks.goto).toHaveBeenLastCalledWith('/organize/duplicates?show=needs-you', {
			reset: false
		});
		void unmount(drawn!);
		document.body.innerHTML = '';
		mocks.at.url = new URL('http://sift.test/organize/duplicates?show=needs-you');
		await draw();
		await press('Show all groups');
		expect(mocks.goto).toHaveBeenLastCalledWith('/organize/duplicates', { reset: false });
	});
});

describe('a group of many files', () => {
	const many = (count: number) => Array.from({ length: count }, (_, n) => file(`m${n}`));

	it('draws the first eight and says how many more', async () => {
		queue.groups = [group('m0', { files: many(11), keeper: 'm0' })];
		await draw();
		expect(host.querySelectorAll('.file')).toHaveLength(8);
		expect(words(host.querySelector('.more'))).toBe('and 3 more');
	});

	it('sends a chain to its own screen, with nothing to answer here', async () => {
		queue.groups = [group('m0', { files: many(11), too_big: true, keeper: null })];
		await draw();
		expect(host.querySelectorAll('.file')).toHaveLength(6);
		const way = host.querySelector('.more a');
		expect(words(way)).toBe('and 5 more');
		expect(way?.getAttribute('href')).toBe(
			host.querySelector('.chain-note a')?.getAttribute('href')
		);
		expect(host.querySelector('footer')).toBeNull();
	});

	it('opens a file with the rest of its group to step through', async () => {
		queue.groups = [group('m0', { files: [file('m0'), file('m1', { media_type: 'image' })] })];
		await draw();
		await press('Open m1.mp4');
		expect(mocks.opened).toHaveBeenCalledWith('m1', [
			{ id: 'm0', runs: true },
			{ id: 'm1', runs: false }
		]);
	});
});

describe('an empty list', () => {
	it('offers the comparison now, and says when it was refused', async () => {
		Object.assign(queue, { groups: [], total: 0, needs_you: 0, pending_total: 0 });
		vi.mocked(taskList.run).mockRejectedValue(new ApiError(409, 'busy', 'It is already running'));
		await draw();
		await press('Scan for duplicates now');
		expect(taskList.run).toHaveBeenCalledWith('duplicates', 'now');
		expect(words(host)).toContain('It is already running');
	});
});
