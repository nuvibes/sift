// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * The wall of face groups around its cards: the groups its host hands it, picking by the keys and
 * by a long press, a page turned before the last one answered, an empty wall, and what is said
 * when a read, a restore or a new person fails. The reads and writes are faked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { noServerAt } from '../../../test-setup';

noServerAt('/api/creator-art', '/api/settings/interface');

const calls = vi.hoisted(() => ({
	faceGroups: vi.fn(),
	nameFaces: vi.fn(),
	restoreGroup: vi.fn(),
	create: vi.fn(),
	shown: vi.fn()
}));
const offers = new Map<string, { entry_id: string; name: string }>();

vi.mock('$lib/people/fingerprint-offers', async (importActual) => ({
	...(await importActual<typeof import('$lib/people/fingerprint-offers')>()),
	fingerprintOffers: async () => offers,
	makePersonFromFingerprints: (...a: unknown[]) => calls.create(...a)
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	invalidateAll: vi.fn(async () => {}),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn()
}));
vi.mock('$lib/people/faces.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/people/faces.svelte')>()),
	faceGroups: (...a: unknown[]) => calls.faceGroups(...a),
	nameFaces: (...a: unknown[]) => calls.nameFaces(...a),
	restoreGroup: (...a: unknown[]) => calls.restoreGroup(...a),
	referenceStrengths: async () => null
}));
vi.mock('$lib/people/people.svelte', () => ({
	people: {
		items: [],
		loaded: true,
		loading: false,
		choices: async () => ({ items: [{ id: 'person-1', name: 'Wren Halloway' }], total: 1 })
	}
}));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: (said: unknown) => calls.shown(said) }
}));
vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));

import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import type { FaceGroup } from '$lib/people/faces.svelte';
import FaceGroups from './FaceGroups.svelte';

function group(id: string, status = 'open') {
	return {
		id,
		status,
		size: 1,
		faces: [{ track_id: `${id}-a`, asset_id: 'asset-1', started_ms: 0, ended_ms: 0 }]
	} as unknown as FaceGroup;
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
const cards = () => [...host.querySelectorAll<HTMLElement>('a.faces')];
const pickedCount = () => host.querySelectorAll('a.faces.picked').length;
const drawn = () => cards().map((one) => one.getAttribute('data-tile-id'));

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function render(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FaceGroups, { target: host, props: { status: 'open', ...props } }) as Record<
		string,
		unknown
	>;
	await settle();
}

async function press(name: string) {
	const found = [...document.querySelectorAll<HTMLElement>('button, [role="menuitem"]')].find(
		(one) => words(one) === name
	);
	if (!found) throw new Error(`nothing to press named ${name}`);
	found.click();
	await settle();
}

async function key(init: KeyboardEventInit) {
	window.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }));
	await settle();
}

async function pick(one: HTMLElement) {
	one.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	await settle();
}

async function nameFirstAs(person: string) {
	await press('Add as person');
	const row = () =>
		[...document.querySelectorAll<HTMLElement>('.pick .item')].find((one) =>
			words(one).includes(person)
		);
	await vi.waitFor(() => expect(row()).toBeDefined());
	row()!.click();
	await settle();
}

beforeEach(() => {
	vi.clearAllMocks();
	offers.clear();
	calls.faceGroups.mockResolvedValue({
		groups: [group('pile-1'), group('pile-2')],
		total: 2,
		offset: 0
	});
	calls.nameFaces.mockResolvedValue({ changed: 1, skipped: 0 });
	calls.restoreGroup.mockResolvedValue(undefined);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('picking groups', () => {
	it('picks every group on Ctrl+A, takes it back on Ctrl+Z, and lets go on Escape', async () => {
		await render();
		await key({ key: 'a', ctrlKey: true });
		expect(pickedCount()).toBe(2);

		await key({ key: 'z', ctrlKey: true });
		expect(pickedCount()).toBe(0);

		await pick(cards()[0]);
		await key({ key: 'x' });
		expect(pickedCount()).toBe(1);
		await key({ key: 'Escape' });
		expect(pickedCount()).toBe(0);
	});

	it('picks a group held down', async () => {
		await render();
		const card = cards()[1];
		card.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await new Promise((done) => setTimeout(done, PRESS_HOLD_MS + 20));
		card.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, button: 0 }));
		await settle();

		expect(cards().map((one) => one.classList.contains('picked'))).toEqual([false, true]);
	});
});

describe('groups the host hands over', () => {
	it('draws them without a read, and asks the host to read again once one is named', async () => {
		const onreload = vi.fn();
		await render({ supplied: [group('pile-7')], onreload });
		expect(drawn()).toEqual(['pile-7']);

		await nameFirstAs('Wren Halloway');

		expect(calls.nameFaces).toHaveBeenCalledWith(['pile-7-a'], { personId: 'person-1' }, true);
		expect(onreload).toHaveBeenCalledTimes(1);
		expect(calls.faceGroups).not.toHaveBeenCalled();
	});
});

describe('reading the wall', () => {
	it('draws the page asked for last, whichever answers last', async () => {
		let release: (answer: unknown) => void = () => {};
		calls.faceGroups.mockImplementation(async (_status: string, query: { offset?: number }) => {
			const offset = query.offset ?? 0;
			if (offset === 24) return new Promise((done) => (release = done));
			return { groups: [group(`at-${offset}`)], total: 100, offset };
		});
		let pager: PagerProps | null = null;
		await render({ onpaging: (one: PagerProps | null) => (pager = one) });

		pager!.onnext();
		await settle();
		pager!.onlast();
		await settle();
		release({ groups: [group('at-24')], total: 100, offset: 24 });
		await settle();

		expect(drawn()).toEqual(['at-96']);
	});

	it('says the groups could not be loaded', async () => {
		calls.faceGroups.mockRejectedValue(new Error('down'));
		await render();

		expect(host.textContent).toContain("Those groups couldn't be loaded.");
	});

	it.each([
		['open', 'No faces are waiting for a name.'],
		['ignored', 'Nothing has been discarded.']
	])('says what an empty wall of %s groups is for', async (status, sentence) => {
		calls.faceGroups.mockResolvedValue({ groups: [], total: 0, offset: 0 });
		await render({ status });

		expect(host.textContent).toContain(sentence);
	});
});

describe('when a decision fails', () => {
	it.each([
		[1, "That group couldn't be restored"],
		[2, "Those groups couldn't be restored"]
	])('says so when %i picked could not be restored, and keeps them picked', async (many, said) => {
		calls.faceGroups.mockResolvedValue({
			groups: [group('pile-1', 'ignored'), group('pile-2', 'ignored')],
			total: 2,
			offset: 0
		});
		calls.restoreGroup.mockRejectedValue(new Error('down'));
		await render({ status: 'ignored' });
		for (const card of cards().slice(0, many)) await pick(card);
		cards()[0].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
		await vi.waitFor(() =>
			expect([...document.querySelectorAll('[role="menuitem"]')].map(words)).toContain('Restore')
		);

		[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
			.find((one) => words(one) === 'Restore')
			?.click();
		await settle();

		expect(calls.shown.mock.calls).toEqual([[said]]);
		expect(pickedCount()).toBe(many);
	});

	it('says so when the person a file named could not be created, and keeps asking', async () => {
		offers.set('pile-1', { entry_id: 'e1', name: 'Ada Lumen' });
		calls.create.mockRejectedValue(new Error('down'));
		await render();

		await press('Create a person');

		expect(calls.shown.mock.calls).toEqual([["That person couldn't be created"]]);
		expect(host.textContent).toContain('This group looks like Ada Lumen');
	});
});
