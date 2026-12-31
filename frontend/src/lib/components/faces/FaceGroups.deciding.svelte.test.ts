/*
 * Deciding about face groups from their cards and from the bar: discarding one, deleting its faces,
 * restoring a discarded one, and what is said when any of it fails.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, tick } from 'svelte';

import FaceGroups from './FaceGroups.svelte';
import type { PileStatus } from '$lib/people/faces.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/creator-art', '/api/settings/interface');

const faceGroups = vi.fn();
const ignoreGroup = vi.fn();
const restoreGroup = vi.fn();
const removeFaces = vi.fn();
const pileTrackIds = vi.fn();
const decided = vi.fn();
const shown = vi.fn();
const offers = new Map<string, { entry_id: string; name: string }>();

vi.mock('$lib/people/fingerprint-offers', async (importActual) => ({
	...(await importActual<typeof import('$lib/people/fingerprint-offers')>()),
	fingerprintOffers: async () => offers,
	makePersonFromFingerprints: async () => 'person-made'
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	invalidateAll: vi.fn(async () => {}),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn()
}));
vi.mock('$lib/people/faces.svelte', () => ({
	CROPS_ON_A_CARD: 12,
	PILES_PER_PAGE: 24,
	faceGroups: (...a: unknown[]) => faceGroups(...a),
	nameFaces: vi.fn(),
	ignoreGroup: (...a: unknown[]) => ignoreGroup(...a),
	restoreGroup: (...a: unknown[]) => restoreGroup(...a),
	removeFaces: (...a: unknown[]) => removeFaces(...a),
	pileTrackIds: (...a: unknown[]) => pileTrackIds(...a),
	confirmFace: vi.fn(),
	referenceStrengths: async () => ({ people: {}, target: 20, floor: 5 }),
	regroupFaces: vi.fn(),
	cropUrl: (id: string) => `/api/faces/${id}/crop`
}));
vi.mock('$lib/people/people.svelte', () => ({
	people: {
		items: [],
		loaded: true,
		loading: false,
		choices: async () => ({ items: [], total: 0 }),
		create: vi.fn()
	}
}));
vi.mock('$lib/organize/organize.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/organize/organize.svelte')>()),
	decided: (...a: unknown[]) => decided(...a)
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: (t: string) => shown(t) } }));
vi.mock('$lib/entity/names-now.svelte', () => ({
	askNames: vi.fn(async () => undefined),
	nameNow: () => undefined
}));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));

const DONE = { changed: 2, skipped: 0, reason: null, reason_many: null, vault_locked: false };

function group(id: string, status = 'open') {
	return {
		id,
		status,
		size: 2,
		faces: [
			{ track_id: `${id}-a`, asset_id: 'asset-1', started_ms: 0, ended_ms: 0 },
			{ track_id: `${id}-b`, asset_id: 'asset-2', started_ms: 0, ended_ms: 0 }
		]
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

async function settle() {
	flushSync();
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

async function render(status: PileStatus = 'open') {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FaceGroups, { target: host, props: { status } }) as Record<string, unknown>;
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

async function fromCardMenu(row: string) {
	(host.querySelector('button[aria-label="More for this group"]') as HTMLButtonElement).click();
	await settle();
	await vi.waitFor(() =>
		expect([...document.querySelectorAll('[role="menuitem"]')].map(words)).toContain(row)
	);
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.find((one) => words(one) === row)
		?.click();
	await settle();
}

/** A verb of the menu a right-click on the group's card opens, picking the other groups first. */
async function rightClicked(row: string, at = 0) {
	const card = host.querySelectorAll('a.faces')[at];
	card.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	await settle();
	await vi.waitFor(() =>
		expect([...document.querySelectorAll('[role="menuitem"]')].map(words)).toContain(row)
	);
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.find((one) => words(one) === row)
		?.click();
	await settle();
}

const asks = () => document.querySelector('[role="alertdialog"] .title')?.textContent;

async function confirm(label: string) {
	[
		...document.querySelectorAll<HTMLButtonElement>(
			'[role="alertdialog"] button, [role="dialog"] button'
		)
	]
		.find((one) => words(one) === label)
		?.click();
	await settle();
}

beforeEach(() => {
	vi.clearAllMocks();
	offers.clear();
	faceGroups.mockResolvedValue({ groups: [group('pile-1')], total: 1 });
	ignoreGroup.mockResolvedValue({ decision_id: 'd1' });
	restoreGroup.mockResolvedValue(undefined);
	removeFaces.mockResolvedValue(DONE);
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe("a group's own card", () => {
	it('discards the group after asking, with an undo, and reads the wall again', async () => {
		await render();
		const reads = faceGroups.mock.calls.length;

		await fromCardMenu('Discard');
		expect(document.body.textContent).toContain('Discard this group?');
		await confirm('Discard');

		expect(ignoreGroup).toHaveBeenCalledWith('pile-1');
		expect(decided).toHaveBeenCalledWith('That group is discarded', ['d1'], expect.anything());
		expect(faceGroups.mock.calls.length).toBeGreaterThan(reads);
	});

	it('says so when the group cannot be discarded', async () => {
		ignoreGroup.mockRejectedValue(new Error('down'));
		await render();

		await fromCardMenu('Discard');
		await confirm('Discard');

		expect(shown).toHaveBeenCalledWith("Sift couldn't discard that group");
	});

	it('deletes the faces of the group after asking', async () => {
		await render();

		await fromCardMenu('Delete');
		expect(asks()?.trim()).toBe('Delete the 2 faces in this group?');
		await confirm('Delete');

		expect(removeFaces).toHaveBeenCalledWith(['pile-1-a', 'pile-1-b']);
		expect(decided).toHaveBeenCalledWith('Those faces are deleted', null, expect.anything());
	});

	it('says so when the faces cannot be deleted', async () => {
		removeFaces.mockRejectedValue(new Error('down'));
		await render();

		await fromCardMenu('Delete');
		await confirm('Delete');

		expect(shown).toHaveBeenCalledWith("Sift couldn't delete those faces");
	});
});

describe("a group's right-click menu", () => {
	it('asks before it discards, with the same undo the card gives', async () => {
		await render();

		await rightClicked('Discard');
		expect(asks()?.trim()).toBe('Discard this group?');
		expect(ignoreGroup, 'discarded before anybody answered').not.toHaveBeenCalled();
		await confirm('Discard');

		expect(ignoreGroup.mock.calls).toEqual([['pile-1']]);
		expect(decided).toHaveBeenCalledWith('That group is discarded', ['d1'], expect.anything());
	});

	it('asks about the one group it was opened on, by name where a fingerprints file has one', async () => {
		offers.set('pile-1', { entry_id: 'e1', name: 'Ada Lumen' });
		await render();

		await rightClicked('Delete');
		expect(asks()?.trim()).toBe('Delete the 2 faces in the group that looks like Ada Lumen?');
	});

	it('discards every group picked behind one question, and one press undoes them all', async () => {
		faceGroups.mockResolvedValue({ groups: [group('pile-1'), group('pile-2')], total: 2 });
		ignoreGroup.mockImplementation(async (id: string) => ({ decision_id: `d-${id}` }));
		await render();
		for (const card of host.querySelectorAll('a.faces')) {
			card.dispatchEvent(new MouseEvent('click', { bubbles: true, ctrlKey: true }));
		}
		await settle();

		await rightClicked('Discard');
		expect(asks()?.trim()).toBe('Discard these 2 groups?');
		await confirm('Discard');

		expect(ignoreGroup.mock.calls).toEqual([['pile-1'], ['pile-2']]);
		expect(decided).toHaveBeenCalledWith(
			'Those 2 groups are discarded',
			['d-pile-1', 'd-pile-2'],
			expect.anything()
		);
	});
});

describe('a group of more faces than its card holds', () => {
	it('is deleted whole, never the faces on the card alone', async () => {
		faceGroups.mockResolvedValue({ groups: [{ ...group('pile-1'), size: 501 }], total: 1 });
		const all = Array.from({ length: 501 }, (_, at) => `t${at}`);
		pileTrackIds.mockResolvedValue(all);
		await render();

		await fromCardMenu('Delete');
		expect(asks()?.trim()).toBe('Delete the 501 faces in this group?');
		await confirm('Delete');

		expect(pileTrackIds).toHaveBeenCalledWith('pile-1');
		// The server takes 500 faces a request.
		expect(removeFaces.mock.calls).toEqual([[all.slice(0, 500)], [all.slice(500)]]);
		expect(decided).toHaveBeenCalledTimes(1);
	});
});

describe('a discarded group', () => {
	beforeEach(() => {
		faceGroups.mockResolvedValue({ groups: [group('pile-1', 'ignored')], total: 1 });
	});

	it('is restored from its card', async () => {
		await render('ignored');

		[...host.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one) === 'Restore')
			?.click();
		await settle();

		expect(restoreGroup).toHaveBeenCalledWith('pile-1');
	});

	it('says so when it cannot be restored', async () => {
		restoreGroup.mockRejectedValue(new Error('down'));
		await render('ignored');

		[...host.querySelectorAll<HTMLButtonElement>('button')]
			.find((one) => words(one) === 'Restore')
			?.click();
		await settle();

		expect(shown).toHaveBeenCalledWith("Sift couldn't restore that group");
	});
});
