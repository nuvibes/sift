// SPDX-License-Identifier: AGPL-3.0-or-later
/* The list a menu row opens into: how it closes, what a failure leaves on its rows, and its sheet
   on a phone. The clock is stopped, or the library shuts a flyout that has no layout under it. */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const owner = vi.hoisted(() => ({ missing: false }));
vi.mock('./menu-portal', async (real) => {
	const kept = await real<typeof import('./menu-portal')>();
	return {
		...kept,
		theMenu: () => (owner.missing ? { where: () => null } : kept.theMenu())
	};
});
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ items: [], state: {} })),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));

import { words } from '$lib/design/testing.svelte';
import { forgetUse, remembered } from '$lib/search/frequent.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import { phoneWidth } from './phone-width.svelte';
import RowMenu from './RowMenu.svelte';
import type { PickChoice, Verb, VerbPick } from './verbs';

const CHOICES: PickChoice[] = [
	{ id: 't-dune', name: 'Dune' },
	{ id: 't-reed', name: 'Reed' }
];

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	forgetUse('tag');
});

afterEach(async () => {
	if (instance) await unmount(instance, { outro: false });
	instance = null;
	document.body.innerHTML = '';
	owner.missing = false;
	phoneWidth.yes = false;
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

/** The three-dot menu, opened, with its Tag row opened out into the list. */
async function openTheList(over: Partial<VerbPick> = {}) {
	const pick = vi.fn<VerbPick['pick']>(async () => 'landed');
	const verbs: Verb[] = [
		{
			id: 'tag',
			label: 'Tag',
			icon: 'shoppingmode',
			pick: {
				kind: 'tag',
				plural: 'tags',
				ask: async (typed) => ({
					choices: CHOICES.filter((one) => one.name.toLowerCase().includes(typed.toLowerCase())),
					more: 0
				}),
				pick,
				...over
			}
		},
		{ id: 'hide', label: 'Hide', icon: 'visibility_off', run: () => {} }
	];
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(RowMenu, { target: host, props: { verbs, ids: ['f-otter'], label: 'More' } });
	flushSync();
	host.querySelector('button')?.click();
	flushSync();
	menuRow('Tag').click();
	flushSync();
	await settle();
	expect(list(), 'the list never opened').not.toBeNull();
	return pick;
}

function menuRow(label: string): HTMLElement {
	const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!found) throw new Error(`no ${label} row`);
	return found;
}

const list = () => document.querySelector<HTMLElement>('.pick');

function row(name: string): HTMLElement {
	const found = [...(list()?.querySelectorAll<HTMLElement>('[role^="menuitem"]') ?? [])].find(
		(one) => words(one).includes(name)
	);
	if (!found) throw new Error(`no ${name} in ${words(list())}`);
	return found;
}

/** Pick a row and keep the menu open, as a right press does. */
async function pickAndStay(name: string): Promise<void> {
	const press = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
	row(name).dispatchEvent(press);
	expect(press.defaultPrevented, 'the browser opened its own menu').toBe(true);
	await settle();
}

/** Long enough for a closing list to be gone. */
async function aMoment(): Promise<void> {
	await vi.advanceTimersByTimeAsync(100);
	await settle();
}

async function type(text: string): Promise<void> {
	const box = list()!.querySelector('input')!;
	box.focus();
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	await settle();
}

describe('closing the list', () => {
	it('goes on Escape, leaving the menu it opened from', async () => {
		await openTheList();
		const box = list()!.querySelector('input')!;
		const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		box.focus();
		await aMoment();
		expect(list(), 'it was closing already').not.toBeNull();
		box.dispatchEvent(escape);
		await aMoment();
		expect(list()).toBeNull();
		expect(escape.defaultPrevented).toBe(true);
		expect(menuRow('Hide')).toBeTruthy();
	});

	it('gives way to the row beside it once the pointer rests there', async () => {
		await openTheList();
		list()!.querySelector('input')!.focus();
		const beside = menuRow('Hide');
		/* The library keeps the row from hearing a pointer it thinks is on its way to the list. */
		beside
			.closest('[role="menu"]')!
			.addEventListener('pointermove', (event) => event.stopPropagation(), true);
		beside.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
		await vi.advanceTimersByTimeAsync(150);
		await settle();
		expect(list(), 'crossing the row was enough').not.toBeNull();
		await vi.advanceTimersByTimeAsync(100);
		await settle();
		expect(list()).toBeNull();
	});
});

describe('a pick that fails', () => {
	it('takes the mark back off when the write throws, and does not remember it', async () => {
		let refuse: (why: Error) => void = () => {};
		await openTheList({ pick: () => new Promise((_, no) => (refuse = no)) });
		const before = row('Dune').querySelector('.on-cell')!.innerHTML;
		await pickAndStay('Dune');
		expect(row('Dune').querySelector('.on-cell')!.innerHTML).not.toBe(before);
		refuse(new Error('down'));
		await settle();
		expect(row('Dune').querySelector('.on-cell')!.innerHTML).toBe(before);
		expect(remembered('tag')).toEqual([]);
	});

	it('still picks when what the files are on could not be read', async () => {
		const pick = vi.fn<VerbPick['pick']>(async () => 'landed');
		const unpick = vi.fn<VerbPick['pick']>(async () => 'landed');
		await openTheList({ pick, unpick, already: () => Promise.reject(new Error('down')) });
		expect(row('Dune').getAttribute('aria-checked')).toBe('false');
		await pickAndStay('Dune');
		expect(pick).toHaveBeenCalledWith(['f-otter'], CHOICES[0]);
		expect(unpick).not.toHaveBeenCalled();
		expect(row('Dune').getAttribute('aria-checked')).toBe('true');
	});
});

describe('when the picks are over', () => {
	it('is told once, after the menu has closed', async () => {
		const finished = vi.fn();
		await openTheList({ finished });
		await pickAndStay('Dune');
		await pickAndStay('Reed');
		expect(finished).not.toHaveBeenCalled();
		row('Done').click();
		await vi.advanceTimersByTimeAsync(500);
		await settle();
		expect(finished).toHaveBeenCalledTimes(1);
	});

	it('is told of one created as the menu closed, once it is picked', async () => {
		const finished = vi.fn();
		let answer = (_: { id: string; name: string }) => {};
		const create = () => new Promise<{ id: string; name: string }>((done) => (answer = done));
		const pick = await openTheList({ finished, create });
		await type('Fern');
		row('Create Fern').click();
		await vi.advanceTimersByTimeAsync(500);
		await settle();
		expect(list()).toBeNull();
		expect(finished).not.toHaveBeenCalled();
		answer({ id: 't-fern', name: 'Fern' });
		await settle();
		expect(pick).toHaveBeenCalledWith(['f-otter'], { id: 't-fern', name: 'Fern' });
		expect(finished).toHaveBeenCalledTimes(1);
	});

	it('is told at the pick, in a menu that says nothing about closing', async () => {
		owner.missing = true;
		const finished = vi.fn();
		await openTheList({ finished });
		await pickAndStay('Dune');
		expect(finished).toHaveBeenCalledTimes(1);
	});

	it('is not told when nothing landed', async () => {
		owner.missing = true;
		const finished = vi.fn();
		await openTheList({ finished, pick: async () => 'refused' });
		await pickAndStay('Dune');
		expect(finished).not.toHaveBeenCalled();
	});
});

describe('what a row says', () => {
	it('steps a tag in under the one above it, and names the branch of one that is not', async () => {
		await openTheList({
			ask: async () => ({
				choices: [
					{ id: 'a', name: 'Coast' },
					{ id: 'b', name: 'Marsh', depth: 2 },
					{ id: 'c', name: 'Reed', within: 'Plants' }
				],
				more: 0
			})
		});
		expect(row('Coast').querySelector('.step-in')).toBeNull();
		const step = row('Marsh').querySelector<HTMLElement>('.step-in');
		expect(step?.style.getPropertyValue('--depth')).toBe('2');
		expect(words(row('Reed').querySelector('.within'))).toContain('Plants');
		expect(row('Coast').querySelector('.within')).toBeNull();
	});
});

it('draws the second picture where the first cannot be had', async () => {
	/* The library asks for a picture through one of these before it draws it. */
	const asked: { src: string; onerror?: () => void }[] = [];
	vi.stubGlobal(
		'Image',
		class {
			src = '';
			constructor() {
				asked.push(this);
			}
		}
	);
	const picture = { src: '/api/tags/t-dune/cover', instead: '/api/assets/f-heron/frame' };
	await openTheList({
		ask: async () => ({ choices: [{ id: 't-dune', name: 'Dune', picture }], more: 0 })
	});
	const drawn = () => row('Dune').querySelector('img.picture')?.getAttribute('src');
	expect(drawn()).toBe(picture.src);
	for (const one of asked) one.onerror?.();
	await settle();
	expect(drawn()).toBe(picture.instead);
});

describe('a name that is not there', () => {
	it('is created and picked by a right press, with the menu left open', async () => {
		const create = vi.fn(async (name: string) => ({ id: 't-new', name }));
		const pick = await openTheList({ create });
		await type('sedge');
		await pickAndStay('Create sedge');
		expect(create).toHaveBeenCalledExactlyOnceWith('sedge');
		expect(pick).toHaveBeenCalledWith(['f-otter'], { id: 't-new', name: 'sedge' });
		expect(list()).not.toBeNull();
	});

	it('is said to match nothing where none can be created', async () => {
		await openTheList();
		await type('sedge');
		expect(words(list())).toContain('Nothing matches what you typed.');
		expect(words(list())).not.toContain('Create');
	});
});

describe('on a phone', () => {
	const stroke = (type: string, y: number) =>
		document.querySelector('.menu-sheet:has(.pick) .menu-sheet-head')!.dispatchEvent(
			new PointerEvent(type, {
				bubbles: true,
				pointerType: 'touch',
				isPrimary: true,
				pointerId: 1,
				clientX: 100,
				clientY: y
			})
		);

	it('is a sheet headed with what is being picked, put away by a stroke down its head', async () => {
		phoneWidth.yes = true;
		const pick = await openTheList();
		const sheet = list()!.closest('.menu-sheet');
		expect(words(sheet!.querySelector('.menu-sheet-head'))).toBe('Tag');
		await pickAndStay('Reed');
		expect(pick).toHaveBeenCalledWith(['f-otter'], CHOICES[1]);
		list()!.querySelector('input')!.focus();
		stroke('pointerdown', 100);
		stroke('pointerup', 104);
		await aMoment();
		expect(list(), 'a tap on the head put it away').not.toBeNull();
		stroke('pointerdown', 100);
		stroke('pointerup', 300);
		await aMoment();
		expect(list()).toBeNull();
	});

	it('goes back to the rows it came from by its arrow and by Back', async () => {
		phoneWidth.yes = true;
		hasCloseWatcher();
		await openTheList();
		list()!
			.closest('.menu-sheet')!
			.querySelector<HTMLButtonElement>('button[aria-label="Back"]')!
			.click();
		await aMoment();
		expect(list()).toBeNull();
		expect(document.querySelector('.menu-sheet'), 'the whole menu went').not.toBeNull();
		[...document.querySelectorAll('[role="menuitem"]')]
			.find((one) => words(one) === 'Tag')!
			.dispatchEvent(
				new PointerEvent('pointermove', {
					bubbles: true,
					cancelable: true,
					pointerType: 'mouse'
				})
			);
		await aMoment();
		expect(list(), 'a mouse passing over opened it again').toBeNull();
		expect(pressBack()).toBe(true);
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('.menu-sheet')).toBeNull();
		});
		vi.unstubAllGlobals();
	});
});
