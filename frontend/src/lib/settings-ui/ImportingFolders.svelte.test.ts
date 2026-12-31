/* A folder's own answers, each row called by what it answers. */

import { words } from '$lib/design/testing.svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ fetchFolderAnswers: vi.fn() }));

vi.mock('$lib/library/importing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/importing')>()),
	fetchFolderAnswers: mocks.fetchFolderAnswers,
	setFolderAnswers: vi.fn()
}));

import ImportingFolders from './ImportingFolders.svelte';
import DrilldownPage from './DrilldownPage.svelte';
import { drilldown } from './drilldown.svelte';

let host: HTMLDivElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	drilldown.close();
});

async function open(list: Record<string, unknown>): Promise<void> {
	mocks.fetchFolderAnswers.mockResolvedValue(list);
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	mount(DrilldownPage, { target: host, props: { behind: 'Importing' } });
	await vi.waitFor(() => expect(host.querySelector('button')).not.toBeNull(), { interval: 1 });
	const edit = [...host.querySelectorAll('button')].find((one) => words(one) === 'Edit');
	expect(edit, 'the folder row has no Edit').toBeDefined();
	edit!.click();
	for (let turn = 0; turn < 4; turn += 1) await tick();
	flushSync();
}

it('calls each key by the name the list sends, a retired one by the task it became', async () => {
	await open({
		folders: [{ root_id: 'root-1', name: 'Holiday', answers: {} }],
		keys: ['importing.generate', 'performance.generate_previews'],
		labels: {
			'importing.generate': 'Generate thumbnails and previews',
			'performance.generate_previews': 'Hover previews'
		}
	});

	const text = host.textContent ?? '';
	expect(text).toContain('Generate thumbnails and previews');
	expect(text).toContain('Hover previews');
	expect(text, 'a raw key reached the page').not.toContain('importing.generate');
});

it("names each folder's Edit by its folder, so a screen reader can tell them apart", async () => {
	// A pane of them all called "Edit" is a list of identical names to a screen reader.
	mocks.fetchFolderAnswers.mockResolvedValue({
		folders: [
			{ root_id: 'root-1', name: 'Holiday', answers: {} },
			{ root_id: 'root-2', name: 'Beach', answers: {} }
		],
		keys: [],
		labels: {}
	});
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => expect(host.querySelector('button')).not.toBeNull(), { interval: 1 });

	const names = [...host.querySelectorAll('button')]
		.filter((one) => words(one) === 'Edit')
		.map((one) => one.getAttribute('aria-label'));
	expect(names).toEqual(['Edit Holiday', 'Edit Beach']);
});

it('says on a folder which of its own settings are on and which are off', async () => {
	mocks.fetchFolderAnswers.mockResolvedValue({
		folders: [
			{ root_id: 'root-1', name: 'Holiday', answers: { a: true, b: false, c: true } },
			{ root_id: 'root-2', name: 'Beach', answers: {} }
		],
		keys: ['a', 'b', 'c'],
		labels: { a: 'Hover previews', b: 'Find faces', c: 'Watermarks' }
	});
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() =>
		expect(host.textContent).toContain('On: Hover previews, Watermarks. Off: Find faces.')
	);
});

it('falls back to the key only when the list names nothing for it', async () => {
	await open({
		folders: [{ root_id: 'root-1', name: 'Holiday', answers: {} }],
		keys: ['importing.generate']
	});

	expect(host.textContent ?? '').toContain('importing.generate');
});

it("draws the server's folder words for a key and the help under it", async () => {
	/* The server names a retired key by what a folder's answer does (only what happens as a file
	   ARRIVES there), declared where the key was retired, and sends the help with it. */
	await open({
		folders: [{ root_id: 'root-1', name: 'Holiday', answers: {} }],
		keys: ['music.fingerprint'],
		labels: { 'music.fingerprint': 'Fingerprint music as files are imported' },
		helps: {
			'music.fingerprint':
				"Read each file's sound once as it's imported, so Sift can name its song, when Generate runs for this folder."
		}
	});

	const text = (host.textContent ?? '').replace(/\s+/g, ' ');
	expect(text).toContain('Fingerprint music as files are imported');
	expect(text).toContain('when Generate runs for this folder.');
	// And a folder that has said nothing follows the library, which is off out of the box.
	expect(text).toContain('Default');
});

it('draws the first five folders, and more by a press, so the pane reads as its own rows first', async () => {
	mocks.fetchFolderAnswers.mockResolvedValue({
		folders: Array.from({ length: 12 }, (_, at) => ({
			root_id: `root-${at}`,
			name: `Folder ${at}`,
			answers: {}
		})),
		keys: [],
		labels: {}
	});
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => expect(host.textContent).toContain('Folder 0'), { interval: 1 });

	const edits = () => [...host.querySelectorAll('button')].filter((one) => words(one) === 'Edit');
	expect(edits()).toHaveLength(5);
	expect(host.querySelector('details')).toBeNull();
	const more = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes('more')
	)!;
	expect(more.textContent?.trim()).toBe('Show 5 more');
	more.click();
	flushSync();
	expect(edits()).toHaveLength(10);
	expect(host.textContent).toContain('10 of 12 library folders');
});

it('says nothing about how many folders there are until it has been answered', async () => {
	let answer: (list: unknown) => void = () => {};
	mocks.fetchFolderAnswers.mockReturnValue(new Promise((done) => (answer = done)));
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	flushSync();

	expect(host.textContent).not.toContain('No library folders yet');
	expect(host.querySelectorAll('[aria-busy="true"]')).toHaveLength(1);

	answer({ folders: [], keys: [], labels: {} });
	await vi.waitFor(() => expect(host.textContent).toContain('No library folders yet'), {
		interval: 1
	});
	expect(host.querySelector('[aria-busy="true"]')).toBeNull();
});

it('draws its heading on a library with no folders yet, so its address still lands', async () => {
	mocks.fetchFolderAnswers.mockResolvedValue({ folders: [], keys: [], labels: {} });
	drawn = mount(ImportingFolders, { target: host }) as Record<string, unknown>;
	await vi.waitFor(() => expect(host.textContent).toContain('No library folders yet'), {
		interval: 1
	});

	expect(
		host.querySelector('[id="importing.folders"]'),
		'the group keeps its address'
	).not.toBeNull();
	expect(host.querySelector('details'), 'nothing to fold').toBeNull();
});

it("opens one folder's page by its root, as the folder's menu on Folders does", async () => {
	mocks.fetchFolderAnswers.mockResolvedValue({
		folders: [
			{ root_id: 'root-1', name: 'Holiday', answers: {} },
			{ root_id: 'root-2', name: 'Beach', answers: { 'importing.generate': false } }
		],
		keys: ['importing.generate'],
		labels: { 'importing.generate': 'Generate thumbnails and previews' }
	});
	const group = mount(ImportingFolders, { target: host }) as {
		editRoot(id: string): Promise<void>;
	};
	drawn = group as unknown as Record<string, unknown>;

	await group.editRoot('root-2');

	expect(drilldown.title, 'the menu opened no page').toBe('Beach');
});

it('names on Tasks each folder that answers for itself, as the way to where that is set', async () => {
	mocks.fetchFolderAnswers.mockResolvedValue({
		folders: [
			{ root_id: 'root-1', name: 'Holiday', answers: {} },
			{ root_id: 'root-2', name: 'Beach', answers: { 'importing.generate': false } }
		],
		keys: [],
		labels: {}
	});
	drawn = mount(ImportingFolders, { target: host, props: { pointer: true } }) as Record<
		string,
		unknown
	>;
	await vi.waitFor(() => expect(host.textContent).toContain('Beach has its own settings.'), {
		interval: 1
	});

	const link = host.querySelector('[id="tasks.folder-settings"] a');
	expect(link?.getAttribute('href')).toBe('/settings/library#importing.folders');
	expect(host.querySelector('[id="importing.folders"]'), 'the group is drawn twice').toBeNull();
	expect(host.querySelector('button'), 'a setting is changed here').toBeNull();
	expect([...host.querySelectorAll('a')].map((one) => words(one))).toContain('Beach');
});
