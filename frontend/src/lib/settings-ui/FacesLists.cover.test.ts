/* The lists on the Faces pane when something is refused, and what they read again afterwards. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import type { SettingEntry } from '$lib/settings-ui/settings';

type Listed = { read: number; onchanged: () => void };

const mocks = vi.hoisted(() => {
	const held: Record<string, Listed> = {};
	/** Stands in for a list with its own test file, keeping what the pane hands it. */
	const child = (name: string) => ({
		default: (_anchor: Comment, props: Listed) => {
			held[name] = props;
			return {};
		}
	});
	return {
		held,
		child,
		get: vi.fn(),
		show: vi.fn(),
		knownPeople: vi.fn(),
		startersOffer: vi.fn(),
		useStarters: vi.fn(),
		importPack: vi.fn(),
		exportPack: vi.fn()
	};
});

vi.mock('./WaitingForAFace.svelte', () => mocks.child('waiting'));
vi.mock('./InstalledPacks.svelte', () => mocks.child('packs'));
vi.mock('./FingerprintSubscriptions.svelte', () => mocks.child('subscriptions'));
vi.mock('./ExportPeopleSheet.svelte', () => mocks.child('sheet'));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/people/fingerprint-packs', () => ({
	importPack: mocks.importPack,
	exportPack: mocks.exportPack
}));
vi.mock('$lib/people/faces.svelte', () => ({
	FACES_ENABLED_KEY: 'faces.enabled',
	knownPeople: mocks.knownPeople,
	startersOffer: mocks.startersOffer,
	useStarters: mocks.useStarters
}));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn() }
}));

import FacesLists from './FacesLists.svelte';
import { COPY } from './Faces.search';
import { ApiError } from '$lib/api/client';

const FROM_FILES = 'faces.people_from_files';

function entry(key: string, label: string, value: unknown): SettingEntry {
	return { key, label, value, default: false };
}

function person(over: Record<string, unknown> = {}) {
	return { id: 'p1', name: 'Bryn Calloway', faces: 12, starters: 0, ...over };
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
const save = vi.fn(async (_key: string, _value: unknown) => {});
/** The library list, as the export asks for it. */
let libraries: () => Promise<unknown>;

beforeEach(() => {
	libraries = async () => ({ libraries: [{ name: 'Home movies', current: true }] });
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/libraries') return libraries();
		if (path === '/jobs') return { jobs: [], total: 0 };
		if (path === '/library/browse') {
			return { path: null, entries: [], breadcrumb: [], file_count: 0, nothing_granted: true };
		}
		return { grants: [] };
	});
	mocks.knownPeople.mockResolvedValue({ items: [person()], total: 1, shareable: 1 });
	mocks.startersOffer.mockResolvedValue({ people: 0, who: [] });
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.restoreAllMocks();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw(): Promise<void> {
	const consentEntry = entry('faces.enabled', 'Recognize faces in your library', true);
	const fromFiles = entry(FROM_FILES, 'Create people as faces are recognized', false);
	drawn = mount(FacesLists, {
		target: host,
		props: { enabled: true, entries: new Map([[FROM_FILES, fromFiles]]), consentEntry, save }
	});
	await settle();
}

const row = (id: string) => host.querySelector<HTMLElement>(`[id="${id}"]`);
const press = (id: string) => row(id)?.querySelector<HTMLButtonElement>('.control button');

async function takeIn(): Promise<void> {
	const input = host.querySelector<HTMLInputElement>('input[accept=".zip,application/zip"]')!;
	const file = new File(['x'], 'facial-fingerprints.zip', { type: 'application/zip' });
	Object.defineProperty(input, 'files', { value: [file], configurable: true });
	input.dispatchEvent(new Event('change', { bubbles: true }));
	await settle();
}

it('takes the starters row away once Sift can no longer say who it is for', async () => {
	mocks.startersOffer.mockResolvedValueOnce({
		people: 1,
		who: [{ id: 'p2', name: 'Nadia Vance' }]
	});
	mocks.useStarters.mockResolvedValue({ job_id: 'j1', people: 1 });
	await draw();
	expect(row('faces.starters')?.textContent).toContain('Nadia Vance');

	mocks.startersOffer.mockRejectedValueOnce(new Error('offline'));
	press('faces.starters')?.click();
	await settle();

	expect(mocks.show).toHaveBeenCalledWith(COPY.starters.started(1), { tone: 'success' });
	expect(row('faces.starters')).toBeNull();
	expect(host.textContent).not.toContain('Nadia Vance');
});

it('says so when the starter pictures could not be added, and offers the press again', async () => {
	mocks.startersOffer.mockResolvedValue({ people: 2, who: [] });
	mocks.useStarters.mockRejectedValue(new Error('offline'));
	await draw();

	press('faces.starters')?.click();
	await settle();

	expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.starters.failed, { tone: 'error' });
	expect(press('faces.starters')?.textContent).toContain(COPY.starters.action);
	expect(press('faces.starters')?.disabled).toBe(false);
});

it.each([
	["the server's own reason", new ApiError(400, 'refused', 'It is damaged.'), 'It is damaged.'],
	['that it is not such a file', new ApiError(400, 'refused'), COPY.pack.notOne],
	['that it could not be added', new Error('offline'), COPY.pack.couldNotAdd]
])('says %s for a fingerprints file it did not take', async (_said, refusal, words) => {
	mocks.importPack.mockRejectedValue(refusal);
	await draw();
	const reads = mocks.held.packs.read;
	await takeIn();

	expect(row('faces.pack-import')?.textContent).toContain(words);
	expect(row('faces.pack-import')?.textContent).toContain(COPY.pack.importAction);
	expect(row('faces.pack-import')?.textContent).not.toContain('Imported');
	expect(mocks.held.packs.read).toBe(reads);
});

it("names the exported file for Sift when the library's own name cannot be read", async () => {
	libraries = () => Promise.reject(new Error('offline'));
	mocks.exportPack.mockResolvedValue(new Blob(['zip']));
	URL.createObjectURL = vi.fn(() => 'blob:faces');
	URL.revokeObjectURL = vi.fn();
	const saved: string[] = [];
	vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
		this: HTMLAnchorElement
	) {
		saved.push(this.download);
	});
	await draw();

	press('faces.pack-export')?.click();
	await vi.waitFor(() => expect(saved).toHaveLength(1), { interval: 1 });

	expect(mocks.exportPack.mock.lastCall?.[0]).toBe('Sift');
	expect(saved[0]).toMatch(/^Sift facial fingerprints \d{4}-\d{2}-\d{2}\.zip$/);
});

it.each([
	["the server's own reason", new ApiError(409, 'refused', 'Nobody is left.'), 'Nobody is left.'],
	['that it could not be saved', new Error('offline'), COPY.pack.couldNotSave]
])('says %s when the export is refused', async (_said, refusal, words) => {
	mocks.exportPack.mockRejectedValue(refusal);
	await draw();
	expect(host.textContent).not.toContain(words);

	press('faces.pack-export')?.click();
	await settle();
	expect(host.textContent).toContain(words);
});

it('links a person to their page, and draws one with no page as plain words', async () => {
	mocks.knownPeople.mockResolvedValue({
		items: [person(), person({ id: '', name: 'Esme Wrenfield' })],
		total: 2,
		shareable: 1
	});
	await draw();

	const links = [...host.querySelectorAll<HTMLAnchorElement>('a.who')];
	expect(links.map((one) => [one.textContent, one.getAttribute('href')])).toEqual([
		['Bryn Calloway', '/people/p1']
	]);
	expect(host.querySelector('span.who')?.textContent).toBe('Esme Wrenfield');
});

it.each(['packs', 'subscriptions'])(
	'reads who it knows, who is waiting and the files again when the %s list changes',
	async (list) => {
		await draw();
		const reads = mocks.held.waiting.read;
		mocks.knownPeople.mockResolvedValue({
			items: [person({ name: 'Nadia Vance' })],
			total: 1,
			shareable: 1
		});

		mocks.held[list].onchanged();
		await settle();

		expect(host.querySelector('a.who')?.textContent).toBe('Nadia Vance');
		expect(mocks.held.waiting.read).toBe(reads + 1);
		expect(mocks.held.packs.read).toBe(reads + 1);
	}
);

it('saves whether faces from a file may create people', async () => {
	await draw();
	host
		.querySelector<HTMLButtonElement>(
			'[role="switch"][aria-label="Create people as faces are recognized"], [id="faces.people_from_files-control"]'
		)
		?.click();
	await settle();
	expect(save).toHaveBeenCalledExactlyOnceWith(FROM_FILES, true);
});

it('says it is importing on the press itself while a chosen folder is being read', async () => {
	await draw();
	expect(press('faces.folder-import')?.textContent).toContain(COPY.folder.importAction);
	press('faces.folder-import')?.click();
	await settle();

	// The device's dialog closing gives the window focus back, before the browser has the files.
	document.body.querySelector<HTMLInputElement>('input[webkitdirectory]')?.click();
	window.dispatchEvent(new Event('focus'));
	await settle();
	expect(press('faces.folder-import')?.textContent).toContain(COPY.folder.busy);
});
