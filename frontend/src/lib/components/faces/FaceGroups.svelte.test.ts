import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, tick } from 'svelte';

import FaceGroups from './FaceGroups.svelte';
import { ApiError } from '$lib/api/client';
import source from './FaceGroups.svelte?raw';
import entityCard from '$lib/components/entity/EntityCard.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import type { PileStatus } from '$lib/people/faces.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/creator-art', '/api/settings/interface');

const faceGroups = vi.fn();
const nameFaces = vi.fn();
const ignoreGroup = vi.fn();
const restoreGroup = vi.fn();
const confirmFace = vi.fn();
const referenceStrengths = vi.fn();
const fingerprintOffers = vi.fn();
const makePersonFromFingerprints = vi.fn();
const goneTo = vi.fn();

vi.mock('$lib/people/fingerprint-offers', async (importActual) => ({
	...(await importActual<typeof import('$lib/people/fingerprint-offers')>()),
	fingerprintOffers: (...a: unknown[]) => fingerprintOffers(...a),
	makePersonFromFingerprints: (...a: unknown[]) => makePersonFromFingerprints(...a)
}));

vi.mock('$app/navigation', () => ({
	goto: (to: string) => goneTo(to),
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
	nameFaces: (...a: unknown[]) => nameFaces(...a),
	ignoreGroup: (...a: unknown[]) => ignoreGroup(...a),
	restoreGroup: (...a: unknown[]) => restoreGroup(...a),
	confirmFace: (...a: unknown[]) => confirmFace(...a),
	referenceStrengths: (...a: unknown[]) => referenceStrengths(...a),
	regroupFaces: vi.fn(),
	cropUrl: (id: string) => `/api/faces/${id}/crop`
}));

const EVERYBODY = [{ id: 'person-1', name: 'Ada Lovelace' }];
const madePerson = vi.fn(async (name: string) => ({ id: 'person-new', name }));
const lookedUp: string[] = [];

vi.mock('$lib/people/people.svelte', () => ({
	people: {
		get items() {
			return EVERYBODY;
		},
		loaded: true,
		loading: false,
		choices: async (typed: string) => {
			lookedUp.push(typed);
			const needle = (typed ?? '').trim().toLowerCase();
			const items = EVERYBODY.filter((one) => one.name.toLowerCase().includes(needle));
			return { items, total: items.length };
		},
		create: (name: string) => madePerson(name)
	}
}));

const shown = vi.fn();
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

function group(id: string) {
	return {
		id,
		status: 'open',
		size: 3,
		faces: [
			{ track_id: `${id}-a`, asset_id: 'asset-1', started_ms: 0, ended_ms: 0 },
			{ track_id: `${id}-b`, asset_id: 'asset-2', started_ms: 0, ended_ms: 0 }
		]
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	faceGroups.mockResolvedValue({ groups: [group('pile-1'), group('pile-2')], total: 2 });
	referenceStrengths.mockResolvedValue({ people: {}, target: 20, floor: 5 });
	nameFaces.mockResolvedValue({ changed: 2, person_id: 'person-new' });
	ignoreGroup.mockResolvedValue({ decision_id: 'd1' });
	restoreGroup.mockResolvedValue(undefined);
	fingerprintOffers.mockResolvedValue(new Map());
	makePersonFromFingerprints.mockResolvedValue('person-made');
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
});

async function render(status: PileStatus = 'open'): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FaceGroups, { target: host, props: { status } }) as Record<string, unknown>;
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await tick();
	flushSync();
	return host;
}

function button(root: HTMLElement, words: string): HTMLButtonElement | undefined {
	return [...root.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
		one.textContent?.includes(words)
	);
}

async function behindTheDoor(root: HTMLElement, words: string): Promise<HTMLElement | undefined> {
	const door = [...root.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
		one.className.includes('more')
	);
	door?.click();
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await tick();
	return [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((row) =>
		(row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').includes(words)
	);
}

function cards(root: HTMLElement): HTMLElement[] {
	return [...root.querySelectorAll<HTMLElement>('a.faces')];
}

function pick(one: HTMLElement) {
	one.dispatchEvent(new MouseEvent('click', { bubbles: true, ctrlKey: true }));
	flushSync();
}

describe('naming a pile', () => {
	it('reads how well everybody is known as the first picker opens, never with the wall', async () => {
		const root = await render();
		expect(referenceStrengths).not.toHaveBeenCalled();
		await openTheList(root);
		expect(referenceStrengths).toHaveBeenCalledOnce();
	});

	async function openTheList(root: HTMLElement): Promise<void> {
		button(root, 'Add as Person')?.click();
		flushSync();
		for (let turn = 0; turn < 4; turn += 1) await tick();
		flushSync();
	}

	function saying(row: Element): string {
		const name = row.querySelector('.name');
		return ((name ?? row).textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
	}

	function rows(): string[] {
		return [
			...document.querySelectorAll('.pick [role="menuitem"], .pick [role="menuitemcheckbox"]')
		].map(saying);
	}

	function press(words: string): void {
		const row = [
			...document.querySelectorAll('.pick [role="menuitem"], .pick [role="menuitemcheckbox"]')
		].find((one) => saying(one) === words);
		if (!(row instanceof HTMLElement)) throw new Error(`there is no row saying ${words}`);
		row.click();
		flushSync();
	}

	async function type(text: string): Promise<void> {
		const input = document.querySelector('.pick input');
		if (!(input instanceof HTMLInputElement)) throw new Error('there is no box to narrow with');
		input.focus();
		input.value = text;
		input.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		await vi.waitFor(() => expect(lookedUp.at(-1)).toBe(text));
		for (let turn = 0; turn < 4; turn += 1) await tick();
		flushSync();
	}

	it('names the whole pile as somebody who already exists, in ONE write', async () => {
		const root = await render();
		await openTheList(root);

		expect(rows()).toContain('Ada Lovelace');
		press('Ada Lovelace');
		for (let turn = 0; turn < 4; turn += 1) await tick();

		expect(nameFaces).toHaveBeenCalledWith(
			['pile-1-a', 'pile-1-b'],
			{ personId: 'person-1' },
			true
		);
		expect(nameFaces).toHaveBeenCalledTimes(1);
	});

	it('offers to add somebody the library does not have yet, and names the pile as them', async () => {
		const root = await render();
		await openTheList(root);
		await type('Nadia Vance');

		expect(rows()).toContain('Create Nadia Vance');
		press('Create Nadia Vance');
		for (let turn = 0; turn < 6; turn += 1) await tick();

		expect(madePerson).not.toHaveBeenCalled();
		expect(nameFaces).toHaveBeenCalledWith(['pile-1-a', 'pile-1-b'], { name: 'Nadia Vance' }, true);
	});

	it('offers no way to create somebody already on the page', async () => {
		const root = await render();
		await openTheList(root);
		await type('Ada Lovelace');

		expect(rows()).toEqual(['Ada Lovelace']);
	});
});

describe('picking several piles', () => {
	it('lets go of one that is picked when it is clicked again', async () => {
		const root = await render();
		const first = cards(root)[0];

		pick(first);
		expect(root.querySelectorAll('a.faces.picked')).toHaveLength(1);

		first.dispatchEvent(new MouseEvent('click', { bubbles: true }));
		flushSync();

		expect(root.querySelectorAll('a.faces.picked')).toHaveLength(0);
	});

	it('discards everything picked, once the one question is answered', async () => {
		const root = await render();
		pick(cards(root)[0]);
		pick(cards(root)[1]);
		expect(root.textContent).toContain('2 groups');

		(await behindTheDoor(root, 'Discard'))?.click();
		for (let turn = 0; turn < 6; turn += 1) await tick();
		expect(ignoreGroup).not.toHaveBeenCalled();
		[...document.querySelectorAll<HTMLButtonElement>('[role="alertdialog"] button')]
			.find((one) => one.textContent?.includes('Discard'))
			?.click();
		for (let turn = 0; turn < 6; turn += 1) await tick();

		expect(ignoreGroup.mock.calls.map(([id]) => id)).toEqual(['pile-1', 'pile-2']);
	});

	it('brings them back instead, on the wall of what was set aside', async () => {
		const root = await render('ignored');
		pick(cards(root)[0]);

		expect(await behindTheDoor(root, 'Discard')).toBeDefined();
		expect((await behindTheDoor(root, 'Discard'))?.getAttribute('aria-disabled')).toBe('true');
		expect((await behindTheDoor(root, 'Restore'))?.getAttribute('aria-disabled')).not.toBe('true');

		(await behindTheDoor(root, 'Restore'))?.click();
		for (let turn = 0; turn < 6; turn += 1) await tick();

		expect(restoreGroup.mock.calls.map(([id]) => id)).toEqual(['pile-1']);
	});

	it('greys the same bar the other way round on the wall of what is waiting', async () => {
		const root = await render('open');
		pick(cards(root)[0]);

		expect((await behindTheDoor(root, 'Discard'))?.getAttribute('aria-disabled')).not.toBe('true');
		expect((await behindTheDoor(root, 'Restore'))?.getAttribute('aria-disabled')).toBe('true');
		expect(button(root, 'Delete')).toBeDefined();
	});
});

describe('a press on a card', () => {
	it('hands a press on the ground to the link that opens the group', async () => {
		const root = await render();
		const card = root.querySelector('.wall > li') as HTMLElement;
		const link = card.querySelector('a[href^="/organize/"]') as HTMLAnchorElement;
		const opened = vi.fn((event: Event) => event.preventDefault());
		link.addEventListener('click', opened);

		card
			.querySelector('.foot .detail')
			?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 }));

		expect(opened).toHaveBeenCalledTimes(1);
		expect(card.querySelector('.card.opens')).not.toBeNull();
	});
});

describe('the question on a card', () => {
	it('asks who the group is, with naming as the button and the rest behind it', async () => {
		const root = await render();
		const card = root.querySelector('.wall > li') as HTMLElement;

		expect(card.querySelector('.foot .section-heading')?.textContent?.trim()).toBe('Who is this?');
		expect(card.querySelector('.foot .detail')?.textContent).toBe(
			'3 faces that look like one Person'
		);
		expect(card.querySelector('.foot .split .lead button')?.textContent).toContain('Add as Person');

		card
			.querySelector('.foot .split .trail button')
			?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		flushSync();
		for (let turn = 0; turn < 2; turn += 1) await tick();
		const rows = [...document.querySelectorAll('[role="menuitem"]')].map(
			(row) => row.textContent ?? ''
		);
		expect(rows.some((row) => row.includes('Discard'))).toBe(true);
		expect(rows.some((row) => row.includes('Delete'))).toBe(true);
	});

	it('asks a discarded group nothing, and offers it back', async () => {
		const root = await render('ignored');
		const card = root.querySelector('.wall > li') as HTMLElement;

		expect(card.querySelector('.foot .section-heading')).toBeNull();
		expect(card.querySelector('.foot .detail')?.textContent).toBe('3 faces');
		expect(card.querySelector('.foot button')?.textContent).toContain('Restore');
	});
});

describe('the fingerprints question on a card', () => {
	const offer = { entry_id: 'entry-7', name: 'Liora Fenwick', pile_id: 'pile-2' };

	it('asks to make them a person on the group that looks like them, and on no other', async () => {
		fingerprintOffers.mockResolvedValue(new Map([['pile-2', offer]]));
		const root = await render();
		const [first, second] = [...root.querySelectorAll<HTMLElement>('.wall > li')];

		expect(first.querySelector('.foot .section-heading')?.textContent?.trim()).toBe('Who is this?');
		expect(second.querySelector('.foot .section-heading')?.textContent?.trim()).toBe(
			'This group looks like Liora Fenwick, from a facial fingerprints file. Create a Person for them?'
		);
		expect(second.querySelector('.foot .split .lead button')?.textContent).toContain(
			'Create a Person'
		);
	});

	it('says whom the faces went to where somebody of that name was here', async () => {
		fingerprintOffers.mockResolvedValue(new Map([['pile-2', offer]]));
		makePersonFromFingerprints
			.mockRejectedValueOnce(
				new ApiError(409, 'taken', 'taken', undefined, false, false, {
					people: [{ id: 'person-3', name: 'Liora Fenwick', files: 4 }]
				})
			)
			.mockResolvedValueOnce('person-3');
		const root = await render();
		const second = root.querySelectorAll<HTMLElement>('.wall > li')[1];
		second.querySelector<HTMLButtonElement>('.foot .split .lead button')?.click();
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"] .confirm')).not.toBeNull()
		);
		document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm')?.click();
		await vi.waitFor(() =>
			expect(
				second.querySelector('.foot .section-heading')?.textContent?.replace(/\s+/g, ' ').trim()
			).toBe('Added these faces to Liora Fenwick')
		);

		expect(makePersonFromFingerprints).toHaveBeenLastCalledWith('entry-7', { join: 'person-3' });
	});

	it('makes the person in one press, then links to them', async () => {
		fingerprintOffers.mockResolvedValue(new Map([['pile-2', offer]]));
		const root = await render();
		const second = root.querySelectorAll<HTMLElement>('.wall > li')[1];
		second.querySelector<HTMLButtonElement>('.foot .split .lead button')?.click();
		await vi.waitFor(() => expect(makePersonFromFingerprints).toHaveBeenCalledWith('entry-7'), {
			interval: 1
		});
		await vi.waitFor(
			() => expect(second.querySelector('.foot .section-heading a')).not.toBeNull(),
			{ interval: 1 }
		);

		const link = second.querySelector<HTMLAnchorElement>('.foot .section-heading a');
		expect(link?.textContent).toBe('Liora Fenwick');
		expect(link?.getAttribute('href')).toBe('/people/person-made');
		expect(
			second.querySelector('.foot .section-heading')?.textContent?.replace(/\s+/g, ' ').trim()
		).toBe('Liora Fenwick is now in People');
		expect(second.querySelector('.foot button')).toBeNull();
		expect(nameFaces).not.toHaveBeenCalled();
	});

	it('keeps naming the group as somebody else one press away, on its own page', async () => {
		fingerprintOffers.mockResolvedValue(new Map([['pile-2', offer]]));
		const root = await render();
		const second = root.querySelectorAll<HTMLElement>('.wall > li')[1];
		second
			.querySelector('.foot .split .trail button')
			?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		flushSync();
		for (let turn = 0; turn < 2; turn += 1) await tick();
		const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
			one.textContent?.includes('Open this group')
		);
		expect(row).toBeDefined();
		row?.click();
		await vi.waitFor(() => expect(goneTo).toHaveBeenCalled(), { interval: 1 });
		expect(String(goneTo.mock.calls[0][0])).toContain('pile-2');
	});

	it('asks a discarded group nothing about fingerprints', async () => {
		fingerprintOffers.mockResolvedValue(new Map([['pile-1', { ...offer, pile_id: 'pile-1' }]]));
		const root = await render('ignored');
		expect(root.textContent).not.toContain('fingerprints');
		expect(fingerprintOffers).not.toHaveBeenCalled();
	});
});

describe("a card's menu trigger", () => {
	afterEach(removeStyles);

	it("takes no box by this file's rule, and a person card's rule does not reach it", async () => {
		const trigger = (await render()).querySelector('[data-context-menu-trigger]') as HTMLElement;

		applyStyles(entityCard);
		expect(getComputedStyle(trigger).display).not.toBe('contents');

		applyStyles(source);
		expect(getComputedStyle(trigger).display).toBe('contents');
	});
});
