/* Where downloads land and what they are called: choosing a folder or a downloader, giving a Site
 * its own answers, and what a refused change leaves on the screen. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { movable } from '$lib/library/movable.svelte';
import { pressWithMouse } from '../../test-setup';
import NamingTemplate from './NamingTemplate.svelte';
import { COPY } from './NamingTemplate.search';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	put: vi.fn(),
	post: vi.fn(),
	del: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, put: mocks.put, post: mocks.post, del: mocks.del }
}));

const EVERYTHING = '/site-options/*default*';
const SITE = {
	supported: true,
	names_creators: true,
	default_naming: '',
	name_words: ['site', 'name']
};
const SITES = [
	{ ...SITE, key: 'youtube', name: 'YouTube' },
	{ ...SITE, key: 'discord', name: 'Discord' },
	{ ...SITE, key: 'closed', name: 'Closed down', supported: false }
];
const FOLDERS = [
	{ id: 'f1', root_id: 'r1', parent_id: null, name: 'Clips', rel_path: 'Clips', writable: true },
	{ id: 'f2', root_id: 'r1', parent_id: null, name: 'Stills', rel_path: 'Stills', writable: true }
];
const OWN = { scope: 'youtube', naming: '{name}', dest_folder_id: 'f2', downloader: null };

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 12; round += 1) await tick();
	flushSync();
}

async function draw(sites: unknown[] = [], folder: string | null = 'f1') {
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/site-options') {
			return {
				default: { naming: '{site} - {name}', dest_folder_id: folder, downloader: 'ytdlp' },
				sites,
				tokens: { site: 'The site it came from', name: 'The name the site gave it' },
				downloaders: [
					{ value: '', label: 'Sift' },
					{ value: 'ytdlp', label: 'yt-dlp' }
				]
			};
		}
		if (path === '/supported-sites') return SITES;
		if (path === '/library/roots') return { roots: [{ id: 'r1', name: 'Home', path: 'E:\\Home' }] };
		if (path === '/library/folders') return { folders: FOLDERS };
		return { entries: [], breadcrumb: [], path: '', file_count: 0, files: [] };
	});
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(NamingTemplate, { target: host });
	await settle();
}

const chooser = (label: string) => host.querySelector(`.ui-select[aria-label="${label}"]`);
const rows = () => [...document.querySelectorAll('.ui-select-item')];

async function open(label: string) {
	pressWithMouse(chooser(label));
	await settle();
}

async function pick(label: string, answer: string) {
	await open(label);
	const row = rows().find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === answer
	);
	if (!row) throw new Error(`no answer ${answer}`);
	pressWithMouse(row);
	await settle();
}

/** The Sites with a card, by the name each is folded under. */
const cards = () =>
	[...host.querySelectorAll('.sites > li')].map((one) =>
		one.querySelector('summary')?.textContent?.trim()
	);

beforeEach(() => {
	movable.forget();
	mocks.put.mockResolvedValue(undefined);
	mocks.del.mockResolvedValue(undefined);
	mocks.post.mockResolvedValue({ example: 'A file name.mp4' });
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	delete window.sift;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the download folder', () => {
	it('is saved with the name and the downloader every address already has', async () => {
		await draw();

		await pick(COPY.defaultFolder, 'Stills');

		expect(mocks.put).toHaveBeenCalledExactlyOnceWith(EVERYTHING, {
			body: { naming: '{site} - {name}', dest_folder_id: 'f2', downloader: 'ytdlp' }
		});
		expect(chooser(COPY.defaultFolder)?.textContent).toContain('Stills');
	});

	it('goes back to the folder it was when the change is refused', async () => {
		await draw();
		mocks.put.mockRejectedValue(new ApiError(409, 'Conflict', 'That folder is gone.'));

		await pick(COPY.defaultFolder, 'Stills');

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith('That folder is gone.', {
			tone: 'error',
			failure: expect.anything()
		});
		expect(chooser(COPY.defaultFolder)?.textContent).toContain('Clips');
	});

	it.each([
		[
			'in the words of the server',
			new ApiError(409, 'Conflict', 'That folder is already in another library.'),
			'That folder is already in another library.'
		],
		[
			'when it was added and is still not in the library',
			null,
			"Sift added that folder but couldn't find it in your library. Choose the folder from the list instead."
		]
	])('says why a chosen folder could not be used, %s', async (_when, refusal, sentence) => {
		window.sift = { chooseFolder: async () => 'D:\\Grabs' } as unknown as typeof window.sift;
		await draw();
		mocks.post.mockImplementation(async (path: string) => {
			if (path === '/library/roots' && refusal) throw refusal;
			return {};
		});

		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.includes(COPY.choose))
			?.click();
		const explorer = await vi.waitFor(() => {
			flushSync();
			const found = [...document.querySelectorAll('button')].find((one) =>
				one.textContent?.includes('Choose in Explorer')
			);
			if (!found) throw new Error('no sheet yet');
			return found;
		});
		explorer.click();

		await vi.waitFor(() =>
			expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence, {
				tone: 'error',
				failure: expect.anything()
			})
		);
		await settle();
		expect(mocks.put).not.toHaveBeenCalled();
		expect(chooser(COPY.defaultFolder)?.textContent).toContain('Clips');
	});
});

it('saves the name for other addresses with the folder and downloader beside it', async () => {
	await draw();
	const box = host.querySelector<HTMLInputElement>(`input[aria-label="${COPY.otherAddresses}"]`)!;

	box.value = '{name}';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	box.dispatchEvent(new FocusEvent('blur'));
	await settle();

	expect(mocks.put).toHaveBeenCalledExactlyOnceWith(EVERYTHING, {
		body: { naming: '{name}', dest_folder_id: 'f1', downloader: 'ytdlp' }
	});
});

describe('a Site', () => {
	it('is offered settings of its own only while it is supported and has none', async () => {
		await draw([OWN]);

		await open(COPY.selectSite);

		expect(rows().map((one) => one.textContent?.trim())).toEqual(['Discord']);
	});

	it('is given a card, and nothing is saved until an answer on the card is chosen', async () => {
		await draw();
		expect(host.textContent).toContain(COPY.noneYet);

		await pick(COPY.selectSite, 'Discord');

		expect(cards()).toEqual(['Discord']);
		expect(host.textContent).not.toContain(COPY.noneYet);
		expect(chooser(COPY.selectSite)?.textContent).not.toContain('Discord');
		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('names the folder it follows while it has none of its own', async () => {
		await draw([{ ...OWN, dest_folder_id: null }]);

		await open(COPY.folderFor('YouTube'));

		expect(rows()[0].textContent).toContain(COPY.followFolder);
		expect(rows()[0].textContent).toContain('Clips');
	});

	it('promises no folder to follow where none is set for everything', async () => {
		await draw([{ ...OWN, dest_folder_id: null }], null);

		await open(COPY.folderFor('YouTube'));

		expect(rows()[0].textContent).toContain(COPY.notSet);
		expect(rows()[0].textContent).not.toContain(COPY.followFolder);
	});

	it.each([
		['folder', COPY.folderFor('YouTube'), 'Clips', { dest_folder_id: 'f1' }],
		['downloader', COPY.downloaderFor('YouTube'), 'yt-dlp', { downloader: 'ytdlp' }],
		[
			'way back to the shared folder',
			COPY.folderFor('YouTube'),
			'Default',
			{ dest_folder_id: null }
		]
	])('saves its %s with its other answers', async (_what, label, answer, changed) => {
		await draw([OWN]);

		await pick(label, answer);

		const { scope: _scope, ...kept } = OWN;
		expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/site-options/youtube', {
			body: { ...kept, ...changed }
		});
	});

	it('goes back to the answer it had when a change is refused', async () => {
		await draw([OWN]);
		mocks.put.mockRejectedValue(new Error('down'));

		await pick(COPY.folderFor('YouTube'), 'Clips');

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.notSaved, {
			tone: 'error',
			failure: expect.anything()
		});
		expect(chooser(COPY.folderFor('YouTube'))?.textContent).toContain('Stills');
	});

	it("keeps its card when its settings couldn't be removed, and says so", async () => {
		await draw([OWN]);
		mocks.del.mockRejectedValue(new Error('down'));

		host.querySelector<HTMLElement>(`[aria-label="${COPY.resetSite('YouTube')}"]`)?.click();
		await settle();

		expect(mocks.del).toHaveBeenCalledExactlyOnceWith('/site-options/youtube');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.notUndone, {
			tone: 'error',
			failure: expect.anything()
		});
		expect(cards()).toEqual(['YouTube']);
	});
});
