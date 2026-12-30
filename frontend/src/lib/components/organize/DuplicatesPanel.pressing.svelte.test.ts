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
vi.mock('$lib/player/asset-view', async (original) => ({
	...(await original<Record<string, unknown>>()),
	openAsset: mocks.opened
}));

import { api, ApiError } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import { answered } from '$lib/organize/organize.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { vault } from '$lib/shell/vault.svelte';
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

/* What the server answers of a group's files that are not on the disk. */
let gone: () => { missing: string[] };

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
	gone = () => ({ missing: [] });
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/dedup/groups'
			? queue
			: path.startsWith('/dedup/carry')
				? carry
				: path.endsWith('/missing')
					? gone()
					: { items: [] }) as never);
	vi.spyOn(api, 'post').mockImplementation((async () => answer) as never);
	vi.spyOn(taskList, 'run').mockResolvedValue(undefined as never);
	vi.spyOn(answered, 'changed').mockImplementation(mocks.changed);
	toasts.clear();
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

describe('deleting the other copies of one group', () => {
	it('asks by name, sends that group alone and leaves the rest of the page', async () => {
		await draw();
		await press('Keep b-copy.mp4 instead');
		await press('Delete other copies and keep b-copy.mp4');
		expect(words(dialog())).toContain('Delete the other copies in this group?');
		expect(words(dialog())).toContain(
			`Sift keeps b-copy.mp4 and permanently deletes b.mp4 from your disk, freeing ${formatBytes(1000)}.`
		);
		expect(sent()).toHaveLength(0);

		answer = { settled: 1, removed: 1, refused: 0, unknown: 0 };
		await press('Delete other copies', dialog());

		expect(sent()).toEqual([
			['/dedup/groups/confirm', { body: { groups: [{ ids: ['b', 'b-copy'], keep: 'b-copy' }] } }]
		]);
		expect(toasts.items[0].message).toBe(
			'Kept b-copy.mp4, and permanently deleted b.mp4 from your disk'
		);
	});

	it('counts the files that go where there are several', async () => {
		queue.groups = [group('a', { files: [file('a'), file('a-2'), file('a-3')] })];
		await draw();
		await press('Delete other copies and keep a.mp4');
		expect(words(dialog())).toContain('Sift keeps a.mp4 and permanently deletes the other 2 files');
	});

	it('counts every copy of the files that go, and what they all free', async () => {
		queue.groups = [
			group('a', { files: [file('a'), file('a-2', { copies: 2 }), file('a-3', { copies: 2 })] })
		];
		await draw();
		expect(words(host)).toContain(`3 files, 4 copies would be deleted, frees ${formatBytes(4000)}`);
		await press('Delete other copies and keep a.mp4');
		expect(words(dialog())).toContain(
			`Sift keeps a.mp4 and permanently deletes all 4 copies of the other 2 files from your disk, freeing ${formatBytes(4000)}.`
		);

		answer = { settled: 1, removed: 2, copies: 4, refused: 0, unknown: 0 };
		await press('Delete other copies', dialog());
		expect(toasts.items[0].message).toBe(
			'Kept a.mp4, and permanently deleted all 4 copies of 2 files from your disk'
		);
	});

	it('names a file stored twice with both its copies', async () => {
		queue.groups = [group('a', { files: [file('a'), file('a-2', { copies: 2 })] })];
		await draw();
		await press('Delete other copies and keep a.mp4');
		expect(words(dialog())).toContain(
			`permanently deletes both copies of a-2.mp4 from your disk, freeing ${formatBytes(2000)}.`
		);

		answer = { settled: 1, removed: 1, copies: 2, refused: 0, unknown: 0 };
		await press('Delete other copies', dialog());
		expect(toasts.items[0].message).toBe(
			'Kept a.mp4, and permanently deleted both copies of a-2.mp4 from your disk'
		);
	});

	it('asks about the whole page again after one group was asked about', async () => {
		await draw();
		await press('Delete other copies and keep a.mp4');
		await press('Cancel', dialog());
		await press('Delete other copies on this page');
		expect(words(dialog())).toContain('Across 2 groups');
	});

	it('keeps the file the question named when the list is read again under it', async () => {
		await draw();
		await press('Keep b-copy.mp4 instead');
		await press('Delete other copies and keep b-copy.mp4');
		libraryChanges.changed();
		await settle();
		expect(words(dialog())).toContain('Sift keeps b-copy.mp4 and permanently deletes b.mp4');

		await press('Delete other copies', dialog());
		expect(sent()).toEqual([
			['/dedup/groups/confirm', { body: { groups: [{ ids: ['b', 'b-copy'], keep: 'b-copy' }] } }]
		]);
	});

	it('deletes nothing when the question is canceled', async () => {
		await draw();
		await press('Delete other copies and keep a.mp4');
		await press('Cancel', dialog());
		expect(sent()).toHaveLength(0);
	});

	it('is not offered where nothing is marked to keep, or a file is in Hidden', async () => {
		queue.groups = [
			group('a', { keeper: null }),
			group('b', { files: [file('b'), file('b-copy', { concealed: true })] })
		];
		await draw();
		const labels = [...host.querySelectorAll('button')].map((one) => words(one));
		expect(labels.filter((one) => one === 'Delete other copies')).toEqual([]);
	});
});

describe('confirming the page', () => {
	it('asks about, and sends, the page as it was when it was pressed', async () => {
		await draw();
		await press('Delete other copies on this page');
		queue.groups = [group('c')];
		libraryChanges.changed();
		await settle();
		expect(words(dialog())).toContain('Across 2 groups');

		await press('Delete other copies', dialog());
		const [[, sentBody]] = sent() as unknown as [
			[string, { body: { groups: { keep: string }[] } }]
		];
		expect(sentBody.body.groups.map((one) => one.keep)).toEqual(['a', 'b']);
	});

	it('opens its counts to the files that go and the files that stay, each a link', async () => {
		await draw();
		await press('Delete other copies on this page');
		const lists = [...(dialog().querySelectorAll('details ul') ?? [])];
		expect(lists.map((one) => one.getAttribute('aria-label'))).toEqual([
			'Files Sift deletes permanently',
			'Files Sift keeps'
		]);
		expect(lists.map((one) => [...one.querySelectorAll('li')].map(words))).toEqual([
			['a-copy.mp4', 'b-copy.mp4'],
			['a.mp4', 'b.mp4']
		]);
		expect(lists[0].querySelectorAll('a')).toHaveLength(2);
	});

	it('keeps the copy marked by hand when the list is read again under the question', async () => {
		await draw();
		await press('Keep b-copy.mp4 instead');
		await press('Delete other copies on this page');
		libraryChanges.changed();
		await settle();

		await press('Delete other copies', dialog());
		const [[, sentBody]] = sent() as unknown as [
			[string, { body: { groups: { keep: string }[] } }]
		];
		expect(sentBody.body.groups.map((one) => one.keep)).toEqual(['a', 'b-copy']);
	});

	it('keeps the copy marked by hand after another group was answered', async () => {
		await draw();
		await press('Keep b-copy.mp4 instead');
		answer = { settled: 1, removed: 0, refused: 0, unknown: 0 };
		await press('Keep all', host.querySelector('.groups > li')!);
		queue.groups = [group('b')];
		await press('Keep all', dialog());
		expect(words(host.querySelector('.file.keeping')!)).toContain('b-copy.mp4');

		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(sent().at(-1)).toEqual([
			'/dedup/groups/confirm',
			{ body: { groups: [{ ids: ['b', 'b-copy'], keep: 'b-copy' }] } }
		]);
	});

	it("shows and sends Sift's own choice once the marked copy has left its group", async () => {
		await draw();
		await press('Keep b-copy.mp4 instead');
		queue.groups = [group('b', { files: [file('b'), file('b-third')] })];
		libraryChanges.changed();
		await settle();
		expect(words(host.querySelector('.file.keeping .name')!)).toBe('b.mp4');

		await press('Delete other copies on this page');
		expect(words(dialog())).toContain('Across 1 group');
		await press('Delete other copies', dialog());
		expect(sent()).toEqual([
			['/dedup/groups/confirm', { body: { groups: [{ ids: ['b', 'b-third'], keep: 'b' }] } }]
		]);
	});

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

	it.each([
		[
			['a'],
			0,
			"The file to keep, a.mp4, isn't on your disk, so nothing in its group was deleted. If the file was moved, scan its new folder in Browse, or choose Keep all to take the group off this list."
		],
		[
			['a', 'b'],
			0,
			"2 files to keep aren't on your disk, so nothing in their groups was deleted. If the files were moved, scan their new folders in Browse, or choose Keep all to take each group off this list."
		],
		[
			['b'],
			1,
			"The file to keep, b.mp4, isn't on your disk, so nothing in its group was deleted. If the file was moved, scan its new folder in Browse, or choose Keep all to take the group off this list. 1 group had already changed and was left alone."
		]
	])('says a file to keep is not on the disk: %j, %i changed', async (missing, unknown, said) => {
		answer = { settled: 0, removed: 0, refused: 0, unknown, kept_missing: missing };
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(words(host.querySelector('.problem'))).toBe(said);
		expect(toasts.items).toEqual([]);
	});

	it('says which files the disk kept and which groups had moved', async () => {
		answer = {
			settled: 1,
			removed: 0,
			refused: 2,
			refused_files: ['a-copy', 'b-copy'],
			unknown: 1
		};
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(words(host)).toContain("2 files couldn't be deleted. The folder may be read-only.");
		expect(words(host)).toContain('1 group had already changed and was left alone.');
		expect(toasts.items).toEqual([]);
		const stayed = () =>
			[...host.querySelectorAll('.stayed a')].map((one) => [one.getAttribute('href'), words(one)]);
		expect(stayed()).toEqual([]);
		await press('Show which');
		expect(stayed()).toEqual([
			['/asset/a-copy', 'a-copy.mp4'],
			['/asset/b-copy', 'b-copy.mp4']
		]);
	});

	it('names the one file the disk kept, until Hidden is locked or the next press', async () => {
		answer = { settled: 2, removed: 1, refused: 1, refused_files: ['b-copy'], unknown: 0 };
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		const alert = () => host.querySelector('[role="alert"]');
		expect(words(alert()!)).toBe("Sift couldn't delete b-copy.mp4. The folder may be read-only.");
		expect(alert()!.querySelector('a')?.getAttribute('href')).toBe('/asset/b-copy');
		vault.generation += 1;
		await settle();
		expect(alert()).toBeNull();
	});

	it('says which files it kept and how many it deleted', async () => {
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		const [toast] = toasts.items;
		expect(toast.message).toBe(
			'Kept a.mp4 and b.mp4, and permanently deleted 2 files from your disk'
		);
		expect(toast.pieces.filter((one) => one.kind === 'asset').map((one) => one.id)).toEqual([
			'a',
			'b'
		]);
		expect(toast.action).toBeUndefined();
	});

	it('names the one file it deleted', async () => {
		queue.groups = [group('a')];
		answer = { settled: 1, removed: 1, refused: 0, unknown: 0 };
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(toasts.items[0].message).toBe(
			'Kept a.mp4, and permanently deleted a-copy.mp4 from your disk'
		);
	});

	it('says how many of them went when some did not', async () => {
		answer = { settled: 1, removed: 1, refused: 1, unknown: 0 };
		await draw();
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(toasts.items[0].message).toBe('Permanently deleted 1 of 2 files from your disk');
	});

	it('counts every copy of the page, in the question and in what went', async () => {
		queue.groups = [group('a', { files: [file('a'), file('a-copy', { copies: 3 })] }), group('b')];
		answer = { settled: 1, removed: 1, copies: 3, refused: 1, unknown: 0 };
		await draw();
		await press('Delete other copies on this page');
		expect(words(dialog())).toContain(
			`Sift keeps the marked file and permanently deletes all 4 copies of the other 2 files from your disk, freeing ${formatBytes(4000)}.`
		);
		await press('Delete other copies', dialog());
		expect(toasts.items[0].message).toBe(
			'Permanently deleted all 3 copies of 1 of 2 files from your disk'
		);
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

describe('what Keep all says, and its Undo', () => {
	const settled = { settled: 1, removed: 0, refused: 0, unknown: 0, decision_ids: ['d1'] };
	const reads = () =>
		vi.mocked(api.get).mock.calls.filter(([path]) => path === '/dedup/groups') as unknown as [
			string,
			{ query: Record<string, string> }
		][];

	beforeEach(() => {
		answer = settled;
	});

	it('names the files it kept, each a link', async () => {
		await draw();
		await press('Keep all', host.querySelector('#group-phash\\:b')!);
		await press('Keep all', dialog());
		const [toast] = toasts.items;
		expect(toast.message).toBe(
			"Kept b.mp4 and b-copy.mp4. Sift won't suggest them as duplicates again."
		);
		expect(toast.pieces.filter((one) => one.kind === 'asset').map((one) => one.id)).toEqual([
			'b',
			'b-copy'
		]);
		expect(toast.action?.label).toBe('Undo');
	});

	const AGAIN = 'suggest them as duplicates again, even after another scan.';
	it.each([
		[[], 'Keep all 3 files?', `All 3 files are kept, and Sift won't ${AGAIN}`, 'Kept a.mp4 and 2'],
		[
			['b'],
			'Keep all files?',
			`b.mp4 isn't on your disk. The other 2 files are kept, and Sift won't ${AGAIN}`,
			'Kept a.mp4 and c.mp4.'
		],
		[
			['a', 'b'],
			'Keep all files?',
			`2 files aren't on your disk. The other file, c.mp4, is kept, and Sift won't ${AGAIN}`,
			'Kept c.mp4.'
		],
		[
			['a', 'b', 'c'],
			'Keep all files?',
			`3 files aren't on your disk. Sift won't ${AGAIN}`,
			"Sift won't suggest those files as duplicates again"
		]
	])('says only the files on the disk are kept: %j gone', async (missing, title, says, toast) => {
		queue.groups = [group('a', { files: ['a', 'b', 'c'].map((one) => file(one)) })];
		gone = () => ({ missing });
		await draw();
		await press('Keep all');
		expect(words(dialog())).toContain(title);
		expect(words(dialog())).toContain(says);
		await press('Keep all', dialog());
		expect(toasts.items[0].message).toContain(toast);
	});

	it('claims nothing about the disk when Sift could not tell', async () => {
		gone = () => {
			throw new TypeError('Failed to fetch');
		};
		await draw();
		await press('Keep all');
		expect(words(dialog())).toContain('Keep all files?');
		expect(words(dialog())).toContain(
			"Sift won't suggest these 2 files as duplicates again, even after another scan."
		);
		expect(words(dialog())).not.toContain('kept');
	});

	it('opens the rest of a larger group in place', async () => {
		queue.groups = [group('a', { files: ['a', 'b', 'c'].map((one) => file(one)) })];
		await draw();
		await press('Keep all');
		await press('Keep all', dialog());
		const [toast] = toasts.items;
		expect(toast.message).toContain('Kept a.mp4 and 2 more.');
		const fold = toast.pieces.find((one) => one.rest.length > 0);
		expect(fold?.rest.filter((one) => one.kind === 'asset').map((one) => one.id)).toEqual([
			'b',
			'c'
		]);
	});

	it('undoes the decision the server wrote and reads the page again', async () => {
		await draw();
		await press('Keep all', host.querySelector('#group-phash\\:b')!);
		await press('Keep all', dialog());
		const before = reads().length;
		answer = { undone: true, put_back: 1, of: 1, said: null };
		toasts.items[0].action?.run();
		await settle();
		expect(sent().at(-1)).toEqual(['/workbench/decisions/d1/undo', {}]);
		expect(reads().length).toBe(before + 1);
	});

	it("goes back to the last page when it held only that page's group", async () => {
		mocks.at.url = new URL('http://sift.test/organize/duplicates?from=phash:z&near=24');
		Object.assign(queue, { groups: [group('z')], total: 25, offset: 24 });
		const full = { ...queue };
		await draw();
		await press('Keep all');
		vi.mocked(api.get).mockImplementation((async (
			path: string,
			ask: { query: Record<string, string> }
		) => {
			if (path !== '/dedup/groups') return carry;
			const past = Number(ask.query.offset) >= 24;
			return { ...queue, groups: past ? [] : [group('a')], total: 24, offset: past ? 24 : 0 };
		}) as never);
		await press('Keep all', dialog());
		expect(words(host)).toContain('a.mp4');
		expect(words(host)).not.toContain('z.mp4');

		vi.mocked(api.get).mockImplementation((async (path: string) =>
			path === '/dedup/groups' ? full : carry) as never);
		answer = { undone: true, put_back: 1, of: 1, said: null };
		toasts.items[0].action?.run();
		await settle();
		expect(reads().at(-1)?.[1].query.offset).toBe('24');
		expect(words(host)).toContain('z.mp4');
	});

	it('stays on its page after the page is confirmed', async () => {
		mocks.at.url = new URL('http://sift.test/organize/duplicates?from=phash:z&near=24');
		Object.assign(queue, { groups: [group('z')], total: 72, offset: 24 });
		await draw();
		const before = reads().length;
		await press('Delete other copies on this page');
		await press('Delete other copies', dialog());
		expect(reads().length).toBeGreaterThan(before);
		expect(reads().at(-1)?.[1].query.offset).toBe('24');
	});

	it('says so when the group had already changed, and claims nothing', async () => {
		answer = { settled: 0, removed: 0, refused: 0, unknown: 1, decision_ids: [] };
		await draw();
		await press('Keep all', host.querySelector('#group-phash\\:b')!);
		await press('Keep all', dialog());
		expect(words(host)).toContain('1 group had already changed and was left alone.');
		expect(toasts.items).toEqual([]);
	});
});

describe('Copy details', () => {
	it('is asked first, then tells every duplicate and recounts', async () => {
		carry = { groups: 1, files: 3 };
		await draw();
		expect(words(host)).toContain(
			'3 duplicates can take the details of a copy that looks the same.'
		);
		await press('Copy details');
		expect(sent()).toEqual([]);
		carry = { groups: 0, files: 0 };
		answer = { carried: 1, files: 3 };
		await press('Copy details', dialog());
		expect(toasts.items[0].message).toBe(
			'Copied details to 3 duplicates. See and undo each one in History'
		);
		expect(toasts.items[0].pieces.at(-1)?.href).toBe('/settings/tasks#activity.decisions');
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
