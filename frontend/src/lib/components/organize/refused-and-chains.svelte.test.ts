/* Organize screens as somebody works them: Quarantine (files Sift moved aside, deleted from
 * here), Skipped Files (files left where they were, tried again from here), the folders to read,
 * and one chain of look-alike files (each file opens, and one is kept while the rest go). */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Component } from 'svelte';

const params = vi.hoisted(() => ({ id: 'phash:a1' }));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/organize/duplicates'), state: {}, params }
}));
const opened = vi.hoisted(() => vi.fn());
vi.mock('$lib/player/asset-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/player/asset-view')>()),
	openAsset: opened
}));

const { api, ApiError } = await import('$lib/api/client');
const { session } = await import('$lib/shell/session.svelte');
const QuarantinePanel = (await import('./QuarantinePanel.svelte')).default;
const SkippedPanel = (await import('./SkippedPanel.svelte')).default;
const ChainDetail = (await import('./ChainDetail.svelte')).default;
const FolderPanel = (await import('./FolderPanel.svelte')).default;

/** What the server answers, by path; anything else is out of reach. */
let answers: Record<string, unknown> = {};
let host: HTMLElement | undefined;
let drawn: Record<string, unknown> | undefined;

beforeEach(() => {
	answers = {};
	session.viewer = { role: 'admin', username: 'ava' } as typeof session.viewer;
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path in answers) return structuredClone(answers[path]) as never;
		throw new Error('offline');
	});
	opened.mockClear();
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 4; turn += 1) {
		await tick();
		await Promise.resolve();
		flushSync();
	}
}

async function draw(component: Component<Record<string, never>>): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(component, { target: host });
	await settle();
	return host;
}

function said(where: HTMLElement): string {
	return (where.textContent ?? '').replace(/\s+/g, ' ');
}

function button(where: ParentNode, name: string): HTMLButtonElement {
	const found = [...where.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === name || one.textContent?.trim() === name
	);
	if (!found) throw new Error(`no button named ${name}`);
	return found;
}

const QUARANTINED = {
	id: 'q-1.mp4',
	original_name: 'beach clip.mp4',
	reason: 'signature_not_allowed',
	detected: 'html',
	origin: 'download',
	explained: true,
	quarantined_at: 1_700_000_000,
	size_bytes: 2048
};

describe('Quarantine', () => {
	it('says when nothing is quarantined', async () => {
		answers['/library/quarantine'] = { moved: [], left_alone: [], keep_days: 30 };
		const where = await draw(QuarantinePanel);
		expect(said(where)).toContain('Nothing quarantined');
		expect(said(where)).toContain('Choose how long to keep files');
	});

	it('says so when the list cannot be read', async () => {
		const where = await draw(QuarantinePanel);
		expect(said(where)).toContain("Quarantined files couldn't be loaded.");
	});

	it('lists each file with why it was refused, and deletes one only after a confirm', async () => {
		answers['/library/quarantine'] = { moved: [QUARANTINED], left_alone: [], keep_days: 30 };
		const removed = vi.spyOn(api, 'del').mockImplementation(async () => {
			answers['/library/quarantine'] = { moved: [], left_alone: [], keep_days: 30 };
			return undefined as never;
		});
		const where = await draw(QuarantinePanel);
		expect(said(where)).toContain('beach clip.mp4');
		expect(said(where)).toContain('from a download');

		button(where, 'Delete beach clip.mp4 permanently').click();
		await settle();
		expect(removed).not.toHaveBeenCalled();
		expect(said(document.body)).toContain(
			'beach clip.mp4 is permanently deleted from the computer running Sift, which has no other copy'
		);

		button(document.body, 'Delete permanently').click();
		await settle();
		expect(removed).toHaveBeenCalledWith('/library/quarantine/q-1.mp4');
		expect(said(where)).toContain('Nothing quarantined');
	});
});

describe('Skipped Files', () => {
	const ROOT = {
		root_id: 'r1',
		root_name: 'Holiday drive',
		rejections_total: 1,
		rejections: [
			{
				rel_path: 'trip/empty.jpg',
				reason: 'empty',
				detected: null,
				first_seen_at: 1_700_000_000,
				last_seen_at: 1_700_000_000,
				size_bytes: 0
			}
		]
	};

	it('says when nothing is skipped', async () => {
		answers['/library/quarantine'] = { moved: [], left_alone: [], keep_days: 0 };
		const where = await draw(SkippedPanel);
		expect(said(where)).toContain('Nothing skipped');
	});

	it('says so when the list cannot be read', async () => {
		const where = await draw(SkippedPanel);
		expect(said(where)).toContain("Skipped files couldn't be loaded.");
	});

	it('groups files under their folder and tries one again in the next scan', async () => {
		answers['/library/quarantine'] = { moved: [], left_alone: [ROOT], keep_days: 0 };
		const allowed = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
		const where = await draw(SkippedPanel);
		expect(said(where)).toContain('Holiday drive');
		expect(said(where)).toContain('trip/empty.jpg');
		expect(said(where)).toContain('An empty file, last seen');

		button(where, 'Try again with trip/empty.jpg in the next scan').click();
		await settle();
		expect(allowed).toHaveBeenCalledWith('/library/roots/r1/rejections/allow', {
			body: { rel_path: 'trip/empty.jpg' }
		});
	});

	const REMOVED_ROOT = {
		root_id: 'r1',
		root_name: 'Holiday drive',
		rejections_total: 3,
		removed_total: 2,
		rejections: [
			{ ...ROOT.rejections[0] },
			...['trip/a.mp4', 'trip/b.mp4'].map((rel_path) => ({
				rel_path,
				reason: 'removed_from_sift',
				detected: null,
				first_seen_at: 1_700_000_000,
				last_seen_at: 1_700_000_000,
				size_bytes: 10
			}))
		]
	};

	it('says the list holds removed files too when it is empty', async () => {
		answers['/library/quarantine'] = { moved: [], left_alone: [], keep_days: 0 };
		const where = await draw(SkippedPanel);
		expect(said(where)).toContain(
			"Files Sift can't import, and files you removed from Sift, appear here."
		);
	});

	it('brings back the removed files picked in one request', async () => {
		answers['/library/quarantine'] = { moved: [], left_alone: [REMOVED_ROOT], keep_days: 0 };
		const sent = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
		const where = await draw(SkippedPanel);
		expect(said(where)).toContain('Removed from Sift, last seen');
		const boxes = where.querySelectorAll('[role="checkbox"]');
		expect(boxes).toHaveLength(2);

		(boxes[0] as HTMLElement).click();
		await settle();
		expect(said(document.body)).toContain('1 file selected');
		button(document.querySelector('[aria-label="Selection"]') as HTMLElement, 'Try again').click();
		await settle();
		expect(sent).toHaveBeenCalledWith('/library/rejections/bring-back', {
			body: { files: [{ root_id: 'r1', rel_path: 'trip/a.mp4' }], every_removed: false }
		});
	});

	it('brings back every removed file from the count beside the selection', async () => {
		/* More than a wall of files selects by id: one request takes them all. */
		const many = { ...REMOVED_ROOT, rejections_total: 1300, removed_total: 1300 };
		answers['/library/quarantine'] = { moved: [], left_alone: [many], keep_days: 0 };
		const sent = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
		const where = await draw(SkippedPanel);
		(where.querySelector('[role="checkbox"]') as HTMLElement).click();
		await settle();

		button(document.body, 'Select all 1,300').click();
		await settle();
		expect(said(document.body)).toContain('1,300 files selected');
		button(document.querySelector('[aria-label="Selection"]') as HTMLElement, 'Try again').click();
		await settle();
		expect(sent).toHaveBeenCalledWith('/library/rejections/bring-back', {
			body: { files: [], every_removed: true }
		});
	});
});

describe('Folders to read', () => {
	it("draws the folders' list, which says so when it cannot be read", async () => {
		const where = await draw(FolderPanel);
		expect(said(where)).toContain("Folders couldn't be loaded.");
	});
});

describe('one chain of look-alike files', () => {
	function file(id: string, name: string) {
		return {
			id,
			original_filename: name,
			media_type: 'video',
			concealed: false,
			where: null,
			size_bytes: 1_000_000,
			width: 1920,
			height: 1080,
			duration_ms: 65_000,
			added_at: null,
			art: null,
			container: 'mp4'
		};
	}
	const CHAIN = {
		method: 'phash',
		distance: 3,
		keeper: null,
		too_big: true,
		files: [file('f1', 'dawn.mp4'), file('f2', 'dusk.mp4'), file('f3', 'noon.mp4')]
	};

	it('draws every file with its facts, and opens one with the chain to step through', async () => {
		answers['/dedup/groups/phash/a1'] = CHAIN;
		const where = await draw(ChainDetail);
		expect(said(where)).toContain('Very similar');
		expect(said(where)).toContain('dusk.mp4');
		expect(said(where)).toContain('1920');

		button(where, 'Open dusk.mp4').click();
		expect(opened).toHaveBeenCalledWith('f2', [
			{ id: 'f1', runs: true },
			{ id: 'f2', runs: true },
			{ id: 'f3', runs: true }
		]);
	});

	it('keeps one and asks before the other two go', async () => {
		answers['/dedup/groups/phash/a1'] = CHAIN;
		const checked = vi.spyOn(api, 'post').mockRejectedValue(new Error('offline'));
		const where = await draw(ChainDetail);
		button(where, 'Keep dawn.mp4 and delete the other 2').click();
		await settle();
		/* The dialog opens on the other two and asks what deleting them would reach. */
		expect(checked).toHaveBeenCalledWith('/assets/delete/check', {
			body: { asset_ids: ['f2', 'f3'] }
		});
	});

	it('says plainly when the chain is no longer there', async () => {
		vi.mocked(api.get).mockRejectedValue(new ApiError(404, 'Not Found'));
		const where = await draw(ChainDetail);
		expect(said(where)).toContain('That chain is no longer here');
	});

	it('says so when the chain cannot be read', async () => {
		const where = await draw(ChainDetail);
		expect(said(where)).toContain("That chain couldn't be loaded.");
	});
});
