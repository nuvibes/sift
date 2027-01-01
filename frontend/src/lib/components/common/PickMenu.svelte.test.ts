// quirk: In jsdom the menu library closes a submenu about twenty milliseconds after it opens
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { ApiError } from '$lib/api/client';
import RowMenu from './RowMenu.svelte';
import Probe from './PickMenuInlineProbe.test.svelte';
import menuRow from './ContextMenuItem.svelte?raw';
import type { OnAlready, PickChoice, PickLanded, PickPage, Verb } from './verbs';
import { forgetUse, noteUse, remembered } from '$lib/search/frequent.svelte';

const naming = vi.hoisted(() => ({ names: {} as Record<string, string> }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			if (path !== '/search/names-now') return { state: {} };
			const ids = (options?.query?.id as string[] | undefined) ?? [];
			return {
				items: ids.filter((id) => id in naming.names).map((id) => ({ id, name: naming.names[id] }))
			};
		}),
		post: vi.fn(),
		put: vi.fn(async () => undefined),
		del: vi.fn()
	},
	ApiError: class extends Error {
		constructor(
			readonly status: number,
			message: string,
			readonly detail?: string
		) {
			super(message);
		}
	}
}));

const shown = vi.hoisted(() => ({ toasts: [] as string[] }));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: vi.fn((words: string) => shown.toasts.push(words)) }
}));

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

function takeDown() {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
}

afterEach(() => {
	takeDown();
	vi.useRealTimers();
});

beforeEach(() => {
	vi.useFakeTimers();
	forgetUse('collection');
	forgetUse('tag');
	naming.names = { 'c-amber': 'Amber', 'c-blue': 'Blue hour', 'c-dune': 'Dune', 'c-far': 'Zephyr' };
});

const CHOICES = [
	{ id: 'c-amber', name: 'Amber' },
	{ id: 'c-blue', name: 'Blue hour' },
	{ id: 'c-dune', name: 'Dune' }
];

const PICKED = vi.fn();
const MADE = vi.fn(async (name: string) => ({ id: 'c-made', name }));

function pageFor(typed: string, rows = CHOICES, more = 0): PickPage {
	const needle = typed.trim().toLowerCase();
	const matched =
		needle === '' ? rows : rows.filter((one) => one.name.toLowerCase().includes(needle));
	return { choices: [...matched], more };
}

const ASKED = vi.fn(async (typed: string) => pageFor(typed));
const UNPICKED = vi.fn();

function verbs(
	over: {
		ask?: (typed: string) => Promise<PickPage>;
		making?: boolean;
		already?: Record<string, OnAlready> | (() => Promise<Record<string, OnAlready>>);
		pick?: (ids: string[], choice: PickChoice) => Promise<PickLanded>;
		unpick?: (ids: string[], choice: PickChoice) => Promise<PickLanded>;
	} = {}
): Verb[] {
	return [
		{
			id: 'collect',
			label: 'Collection',
			icon: 'box',
			run: () => {},
			pick: {
				kind: 'collection',
				plural: 'Collections',
				ask: over.ask ?? ASKED,
				pick: over.pick ?? PICKED,
				...(over.already
					? {
							already:
								typeof over.already === 'function'
									? over.already
									: async () => (over.already as Record<string, OnAlready>) ?? {},
							unpick: over.unpick ?? UNPICKED
						}
					: {}),
				...(over.making === false ? {} : { create: MADE })
			}
		},
		{ id: 'hide', label: 'Hide', icon: 'visibility_off', run: () => {} }
	];
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function openTheList(list = verbs(), rowLabel = 'Collection'): Promise<void> {
	takeDown();
	host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(RowMenu, { target: host, props: { verbs: list, ids: ['f1'], label: 'More' } });
	flushSync();

	host.querySelector('button')?.click();
	flushSync();

	const trigger = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
		(row.textContent ?? '').includes(rowLabel)
	);
	if (!(trigger instanceof HTMLElement)) throw new Error('the row that opens out is not there');
	trigger.click();
	flushSync();
	await settle();
}

function box(): HTMLInputElement {
	const found = document.querySelector('.pick input');
	if (!(found instanceof HTMLInputElement)) throw new Error('there is no box to narrow with');
	return found;
}

async function type(text: string): Promise<void> {
	const input = box();
	input.focus();
	input.value = text;
	input.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.advanceTimersByTimeAsync(200);
	await settle();
}

const ANY_ROW = '.pick [role="menuitem"]:not([data-finish]), .pick [role="menuitemcheckbox"]';
const DONE = '.pick [data-finish]';

function rows(): string[] {
	return [...document.querySelectorAll(ANY_ROW)].map((row) =>
		(row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim()
	);
}

function marks(): (string | null)[] {
	return [...document.querySelectorAll(ANY_ROW)].map((row) => row.getAttribute('aria-checked'));
}

function restLine(): string | null {
	return document.querySelector('.pick .rest')?.textContent?.trim() ?? null;
}

function rowSaying(words: string): HTMLElement {
	const row = [...document.querySelectorAll(ANY_ROW)].find(
		(one) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim() === words
	);
	if (!(row instanceof HTMLElement)) throw new Error(`there is no row saying ${words}`);
	return row;
}

function press(words: string): void {
	rowSaying(words).click();
	flushSync();
}

function rightPress(words: string): MouseEvent {
	const event = new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 });
	rowSaying(words).dispatchEvent(event);
	flushSync();
	return event;
}

// quirk: jsdom runs no animation, so a menu the library has closed stays in the document
function menuIsOpen(): boolean {
	return (
		document.querySelector('[data-dropdown-menu-trigger]')?.getAttribute('aria-expanded') === 'true'
	);
}

function shiftPress(words: string): void {
	rowSaying(words).dispatchEvent(
		new MouseEvent('click', { shiftKey: true, bubbles: true, cancelable: true, button: 0 })
	);
	flushSync();
}

describe('the row that opens out into the list', () => {
	it('is a row that opens out, not a row that does something', async () => {
		await openTheList();

		const trigger = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
			(row.textContent ?? '').includes('Collection')
		);
		expect(trigger?.getAttribute('aria-haspopup')).toBe('menu');
	});

	it('leaves a verb with no list as an ordinary row', async () => {
		await openTheList();

		const hide = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
			(row.textContent ?? '').includes('Hide')
		);
		expect(hide?.getAttribute('aria-haspopup')).toBe(null);
	});

	it('asks for the page when it is opened, and not before', async () => {
		ASKED.mockClear();
		takeDown();
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(RowMenu, {
			target: host,
			props: { verbs: verbs(), ids: ['f1'], label: 'More' }
		});
		flushSync();
		host.querySelector('button')?.click();
		flushSync();
		expect(ASKED).not.toHaveBeenCalled();

		const trigger = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
			(row.textContent ?? '').includes('Collection')
		);
		(trigger as HTMLElement).click();
		flushSync();

		expect(ASKED).toHaveBeenCalledWith('');
	});

	it('asks immediately on opening, without waiting out the debounce', async () => {
		ASKED.mockClear();
		await openTheList();

		expect(ASKED).toHaveBeenCalledTimes(1);
		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
	});
});

describe('the picture on a row', () => {
	const PEOPLE: Verb[] = [
		{
			id: 'assign',
			label: 'Person',
			icon: 'person',
			run: () => {},
			pick: {
				kind: 'person',
				plural: 'people',
				ask: async () => ({
					choices: [
						{ id: 'p-1', name: 'Marisol Vane', picture: { src: '/api/people/p-1/cover' } },
						{ id: 'p-2', name: 'Teodor Blyth', picture: { src: '/api/people/p-2/cover' } }
					],
					more: 0
				}),
				pick: async () => 'landed' as const
			}
		}
	];

	async function openWith(
		choices: { id: string; name: string; picture?: { src: string } }[]
	): Promise<void> {
		await openTheList(verbs({ ask: async () => ({ choices, more: 0 }) }));
	}

	it('draws the face the host resolved, one per row, without asking for it', async () => {
		await openTheList(PEOPLE, 'Person');

		const faces = [...document.querySelectorAll('.pick .face img')].map((one) =>
			one.getAttribute('src')
		);
		expect(faces).toEqual(['/api/people/p-1/cover', '/api/people/p-2/cover']);
	});

	it("wears the verb's own glyph where nobody has chosen a cover", async () => {
		await openTheList();

		expect(document.querySelectorAll('.pick .face img').length).toBe(0);
		expect(document.querySelectorAll('.pick .face.glyph').length).toBe(CHOICES.length);
	});

	it('draws a collection by its cover, the same way it draws a person by their face', async () => {
		await openWith([
			{ id: 'c-1', name: 'Late nights', picture: { src: '/api/collections/c-1/cover' } },
			{ id: 'c-2', name: 'Keep' }
		]);

		const drawn = [...document.querySelectorAll('.pick .face img')].map((one) =>
			one.getAttribute('src')
		);
		expect(drawn).toEqual(['/api/collections/c-1/cover']);
		expect(document.querySelectorAll('.pick .face.glyph').length).toBe(1);
	});
});

describe('a list of tags', () => {
	const TAGS: Verb[] = [
		{
			id: 'tag',
			label: 'Tag',
			icon: 'shoppingmode',
			run: () => {},
			pick: {
				kind: 'tag',
				plural: 'tags',
				ask: async () => ({
					choices: [
						{ id: 't-1', name: 'daylight' },
						{ id: 't-2', name: 'portrait' }
					],
					more: 0
				}),
				pick: async () => 'landed' as const
			}
		}
	];

	it('opens out into the list, exactly as the other four do', async () => {
		await openTheList(TAGS, 'Tag');
		expect(rows()).toEqual(['daylight', 'portrait']);
	});

	it('wears the tag glyph on every row, because a tag has no picture and never will', async () => {
		await openTheList(TAGS, 'Tag');

		expect(document.querySelectorAll('.pick .face img').length).toBe(0);
		expect(document.querySelectorAll('.pick .face.glyph').length).toBe(2);
	});
});

describe('the list inside it', () => {
	it("is the server's own order until this account has picked something", async () => {
		await openTheList();
		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
	});

	it('puts what gets picked in front, and leaves the rest alphabetical under it', async () => {
		noteUse('collection', { id: 'c-dune', name: 'Dune' });
		noteUse('collection', { id: 'c-dune', name: 'Dune' });

		await openTheList();

		expect(rows()).toEqual(['Dune', 'Amber', 'Blue hour']);
	});

	it('draws a remembered row that is not on the page at all', async () => {
		noteUse('collection', { id: 'c-far', name: 'Zephyr' });

		await openTheList();

		expect(rows()).toEqual(['Zephyr', 'Amber', 'Blue hour', 'Dune']);
	});

	it('draws a remembered row under the name it has now, not the one it was picked under', async () => {
		noteUse('collection', { id: 'c-far', name: 'Zephyr' });
		naming.names['c-far'] = 'Zephyr Coast';

		await openTheList();

		expect(rows()).toEqual(['Zephyr Coast', 'Amber', 'Blue hour', 'Dune']);
	});

	it('draws nothing for a remembered row the library no longer has', async () => {
		noteUse('collection', { id: 'c-far', name: 'Zephyr' });
		delete naming.names['c-far'];

		await openTheList();

		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
	});

	it('marks a row that is in front because it was picked lately, and no other', async () => {
		noteUse('collection', { id: 'c-far', name: 'Zephyr' });

		await openTheList();

		const marked = [...document.querySelectorAll('[role="menuitem"], [role="menuitemcheckbox"]')]
			.filter((row) => row.querySelector('[aria-label="Chosen recently"]'))
			.map((row) => row.querySelector('.name')?.textContent?.trim());
		expect(marked).toEqual(['Zephyr']);
	});

	it('puts the last FIVE picked in front, newest first, and the rest alphabetical', async () => {
		for (let at = 0; at < 4; at += 1) noteUse('collection', { id: 'c-blue', name: 'Blue hour' });
		for (const name of ['Quartz', 'Rowan', 'Sable', 'Tundra', 'Umber']) {
			noteUse('collection', { id: `c-${name}`, name });
			naming.names[`c-${name}`] = name;
		}
		noteUse('collection', { id: 'c-dune', name: 'Dune' });

		await openTheList();

		expect(rows()).toEqual(['Dune', 'Umber', 'Tundra', 'Sable', 'Rowan', 'Amber', 'Blue hour']);
	});

	it('writes with the one that was pressed, whole, and remembers it', async () => {
		PICKED.mockClear();
		await openTheList();

		press('Amber');

		expect(PICKED).toHaveBeenCalledWith(['f1'], { id: 'c-amber', name: 'Amber' });

		await openTheList();
		expect(rows()[0]).toBe('Amber');
	});

	it('says so while the page is still on its way', async () => {
		takeDown();
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(RowMenu, {
			target: host,
			props: {
				verbs: verbs({ ask: () => new Promise<PickPage>(() => {}) }),
				ids: ['f1'],
				label: 'More'
			}
		});
		flushSync();
		host.querySelector('button')?.click();
		flushSync();
		const trigger = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
			(row.textContent ?? '').includes('Collection')
		);
		(trigger as HTMLElement).click();
		flushSync();

		expect(rows()).toEqual([]);
		expect(document.querySelector('.pick .waiting')).not.toBe(null);
	});

	it('says so when there is nothing to pick at all', async () => {
		await openTheList(verbs({ ask: async () => ({ choices: [], more: 0 }) }));

		expect(document.querySelector('.pick')?.textContent).toContain('No Collections yet.');
	});
});

describe('the last row, which says what is not on the list', () => {
	it('says how many more there are and what to do about it', async () => {
		await openTheList(verbs({ ask: async (typed) => pageFor(typed, CHOICES, 4) }));

		expect(restLine()).toBe('4 more. Type to filter');
	});

	it('is not a row: there is nothing to press and nothing to arrow onto', async () => {
		await openTheList(verbs({ ask: async (typed) => pageFor(typed, CHOICES, 4) }));

		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
	});

	it('is not drawn when the page is the whole list', async () => {
		await openTheList();

		expect(restLine()).toBe(null);
	});
});

describe('the box at the top', () => {
	const PICKED_INLINE = vi.fn();
	const MADE_INLINE = vi.fn(async (name: string) => ({ id: 't-made', name }));
	const TAGS = [
		{ id: 't-amber', name: 'amber' },
		{ id: 't-blue', name: 'blue hour' },
		{ id: 't-dune', name: 'dune' }
	];
	const ASKED_INLINE = vi.fn(async (typed: string) => pageFor(typed, TAGS));

	async function openTheBox(
		over: { ask?: (typed: string) => Promise<PickPage>; making?: boolean } = {}
	): Promise<void> {
		takeDown();
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(Probe, {
			target: host,
			props: {
				ask: over.ask ?? ASKED_INLINE,
				onpick: PICKED_INLINE,
				...(over.making === false ? {} : { oncreate: MADE_INLINE })
			}
		});
		flushSync();
		host.querySelector('button')?.click();
		flushSync();
		await settle();
	}

	it('is named for what it narrows', async () => {
		await openTheBox();
		expect(box().getAttribute('aria-label')).toBe('Filter the tags list');
	});

	it('asks the server again rather than filtering what is in hand', async () => {
		await openTheBox();
		ASKED_INLINE.mockClear();

		await type('am');

		expect(ASKED_INLINE).toHaveBeenLastCalledWith('am');
		expect(rows()).toEqual(['amber', 'Create am']);
	});

	it('asks once for a run of keystrokes, not once per key', async () => {
		await openTheBox();
		ASKED_INLINE.mockClear();

		const input = box();
		for (const text of ['a', 'am', 'amb']) {
			input.value = text;
			input.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		}
		await vi.advanceTimersByTimeAsync(200);
		await settle();

		expect(ASKED_INLINE).toHaveBeenCalledTimes(1);
		expect(ASKED_INLINE).toHaveBeenCalledWith('amb');
	});

	function enter(): void {
		box().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();
	}

	it('picks on Enter where exactly one thing is left', async () => {
		PICKED_INLINE.mockClear();
		await openTheBox();

		await type('dun');
		enter();

		expect(PICKED_INLINE).toHaveBeenCalledWith({ id: 't-dune', name: 'dune' });
	});

	it('picks nothing on Enter while several still match', async () => {
		PICKED_INLINE.mockClear();
		await openTheBox({ making: false });

		await type('e');
		enter();

		expect(PICKED_INLINE).not.toHaveBeenCalled();
	});

	it('picks nothing on Enter over one row while the server is holding more back', async () => {
		PICKED_INLINE.mockClear();
		await openTheBox({
			ask: async (typed) => ({ choices: pageFor(typed, TAGS).choices.slice(0, 1), more: 2 }),
			making: false
		});

		await type('e');
		enter();

		expect(PICKED_INLINE).not.toHaveBeenCalled();
	});

	it('creates nothing on Enter while several rows still match', async () => {
		PICKED_INLINE.mockClear();
		MADE_INLINE.mockClear();
		await openTheBox();

		await type('e');
		expect(rows()).toContain('Create e');
		enter();

		expect(MADE_INLINE).not.toHaveBeenCalled();
		expect(PICKED_INLINE).not.toHaveBeenCalled();
	});

	it('creates nothing on Enter over one row while the server is holding more back', async () => {
		PICKED_INLINE.mockClear();
		MADE_INLINE.mockClear();
		await openTheBox({
			ask: async (typed) => ({ choices: pageFor(typed, TAGS).choices.slice(0, 1), more: 2 })
		});

		await type('e');
		enter();

		expect(MADE_INLINE).not.toHaveBeenCalled();
		expect(PICKED_INLINE).not.toHaveBeenCalled();
	});

	it('creates on Enter only where nothing here is called that at all', async () => {
		PICKED_INLINE.mockClear();
		MADE_INLINE.mockClear();
		await openTheBox();

		await type('Harbour lights');
		expect(rows()).toEqual(['Create Harbour lights']);
		enter();

		expect(MADE_INLINE).toHaveBeenCalledWith('Harbour lights');
	});

	it("says a refused create in the server's words, and throws nothing", async () => {
		const sentence = 'Too many attempts. Wait a moment and try again.';
		MADE_INLINE.mockRejectedValueOnce(new ApiError(429, sentence, sentence));
		shown.toasts.length = 0;
		await openTheBox();

		await type('Harbour lights');
		enter();
		await settle();

		expect(shown.toasts).toEqual([sentence]);
	});

	it('moves the highlight onto the first row instead, so the next press lands somewhere', async () => {
		await openTheBox();

		await type('e');
		enter();
		await settle();

		const first = document.querySelector(ANY_ROW);
		expect(first?.getAttribute('data-highlighted')).not.toBeNull();
		expect(document.activeElement).toBe(first);
	});

	it('offers to make one when nothing here is called that', async () => {
		await openTheBox();

		await type('Harbour lights');

		expect(rows()).toEqual(['Create Harbour lights']);
	});

	it('does not offer to make one that already exists', async () => {
		await openTheBox();

		await type('amber');

		expect(rows()).toEqual(['amber']);
	});

	it('makes it and picks it in one press', async () => {
		MADE_INLINE.mockClear();
		PICKED_INLINE.mockClear();
		await openTheBox();

		await type('Harbour lights');
		press('Create Harbour lights');
		await settle();

		expect(MADE_INLINE).toHaveBeenCalledWith('Harbour lights');
		expect(PICKED_INLINE).toHaveBeenCalledWith({ id: 't-made', name: 'Harbour lights' });
	});

	it('takes the last line away once typing has narrowed the list to what fits', async () => {
		let more = 4;
		await openTheBox({ ask: async (typed) => pageFor(typed, TAGS, more) });
		expect(restLine()).not.toBe(null);

		more = 0;
		await type('am');

		expect(restLine()).toBe(null);
	});

	it('says how many did not fit here too, in the same words', async () => {
		await openTheBox({ ask: async (typed) => pageFor(typed, TAGS, 7) });

		expect(restLine()).toBe('7 more. Type to filter');
	});

	it('leaves the narrowing standing when a row is pressed', async () => {
		PICKED_INLINE.mockClear();
		await openTheBox();

		await type('am');
		expect(rows()).toEqual(['amber', 'Create am']);

		rightPress('amber');

		expect(PICKED_INLINE).toHaveBeenCalledWith({ id: 't-amber', name: 'amber' });
		await settle();
		expect(remembered('tag').map((one) => one.id)).toEqual(['t-amber']);
		expect(box().value).toBe('am');
		expect(rows()).toEqual(['amber', 'Create am']);
	});

	it('empties the box on the first Escape and closes on the second', async () => {
		await openTheBox();
		await type('am');
		expect(rows()).toEqual(['amber', 'Create am']);

		const escape = (): void => {
			box().dispatchEvent(
				new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
			);
			flushSync();
		};

		escape();
		await vi.advanceTimersByTimeAsync(200);
		await settle();
		expect(box().value).toBe('');
		expect(rows()).toEqual(['amber', 'blue hour', 'dune']);
		expect(menuIsOpen()).toBe(true);

		escape();
		expect(menuIsOpen()).toBe(false);
	});
});

describe('the arrows', () => {
	function pretendItScrolls(height: number, showing: number, at: number): HTMLElement {
		const boxes = [...document.querySelectorAll('[data-scroll-area-viewport]')];
		const viewport = boxes[boxes.length - 1];
		if (!(viewport instanceof HTMLElement)) throw new Error('there is no region to scroll');
		Object.defineProperty(viewport, 'scrollHeight', { value: height, configurable: true });
		Object.defineProperty(viewport, 'clientHeight', { value: showing, configurable: true });
		viewport.scrollTop = at;
		viewport.dispatchEvent(new Event('scroll'));
		flushSync();
		return viewport;
	}

	function arrows(): number {
		return document.querySelectorAll('.pick .scroll-nudge').length;
	}

	it('are not there while the list fits', async () => {
		await openTheList();

		expect(arrows()).toBe(0);
	});

	it('appear at the end there is something past', async () => {
		await openTheList();
		pretendItScrolls(600, 100, 0);

		expect(arrows()).toBe(1);
	});

	it('appear at both ends in the middle of a long list', async () => {
		await openTheList();
		pretendItScrolls(600, 100, 250);

		expect(arrows()).toBe(2);
	});
});

describe('what this selection is already on', () => {
	beforeEach(() => {
		PICKED.mockClear();
		UNPICKED.mockClear();
	});

	it('ticks a row every file is on, and half-ticks one only some are', async () => {
		await openTheList(verbs({ already: { 'c-amber': 'all', 'c-blue': 'some' } }));

		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
		expect(marks()).toEqual(['true', 'mixed', 'false']);
	});

	it('draws no marks at all where nothing was asked', async () => {
		await openTheList();

		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
		expect(marks()).toEqual([null, null, null]);
	});

	it('takes the files off a row that is already ticked, and clears the tick', async () => {
		await openTheList(verbs({ already: { 'c-amber': 'all' } }));

		rightPress('Amber');

		expect(UNPICKED).toHaveBeenCalledTimes(1);
		expect(UNPICKED.mock.calls[0]).toEqual([['f1'], { id: 'c-amber', name: 'Amber' }]);
		expect(PICKED).not.toHaveBeenCalled();
		expect(marks()).toEqual(['false', 'false', 'false']);
	});

	it('puts them all on a row only some are on, rather than taking the rest off', async () => {
		await openTheList(verbs({ already: { 'c-blue': 'some' } }));

		rightPress('Blue hour');

		expect(PICKED).toHaveBeenCalledTimes(1);
		expect(UNPICKED).not.toHaveBeenCalled();
		expect(marks()).toEqual(['false', 'true', 'false']);
	});

	it('gives the half tick a label somebody can point at, and the other two none', async () => {
		await openTheList(verbs({ already: { 'c-amber': 'all', 'c-blue': 'some' } }));

		const labelled = [...document.querySelectorAll(ANY_ROW)].map((row) => {
			const cell = row.querySelector('.on-cell');
			return cell?.parentElement?.classList.contains('target') ? 'labelled' : null;
		});
		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
		expect(labelled).toEqual([null, 'labelled', null]);

		expect(document.querySelectorAll('.pick .on-cell')).toHaveLength(3);
	});

	it('stays open after a RIGHT press, so the next one is one more press', async () => {
		await openTheList(verbs({ already: {} }));

		rightPress('Amber');
		rightPress('Dune');

		expect(PICKED).toHaveBeenCalledTimes(2);
		expect(menuIsOpen()).toBe(true);
		expect(rows()).toEqual(['Amber', 'Blue hour', 'Dune']);
		expect(marks()).toEqual(['true', 'false', 'true']);
	});

	it('offers Done once more than a pick is underway, and Done puts the menu away', async () => {
		await openTheList(verbs({ already: {} }));
		expect(document.querySelector(DONE)).toBeNull();

		rightPress('Amber');
		rightPress('Dune');
		expect(document.querySelector(DONE)?.textContent).toContain('Done');
		document.querySelector<HTMLElement>(DONE)!.click();
		flushSync();

		expect(PICKED).toHaveBeenCalledTimes(2);
		expect(menuIsOpen()).toBe(false);
	});

	it('puts the tick back where the server refused the pick', async () => {
		await openTheList(verbs({ already: {}, pick: async () => 'refused' }));

		rightPress('Amber');
		expect(marks()).toEqual(['true', 'false', 'false']);
		await settle();

		expect(marks()).toEqual(['false', 'false', 'false']);
	});

	it('puts the tick back where the server refused to take them off', async () => {
		await openTheList(verbs({ already: { 'c-amber': 'all' }, unpick: async () => 'refused' }));

		rightPress('Amber');
		await settle();

		expect(marks()).toEqual(['true', 'false', 'false']);
	});

	it('remembers a pick that landed and not one the server refused', async () => {
		await openTheList(verbs({ already: {}, pick: async () => 'refused' }));
		rightPress('Amber');
		await settle();
		expect(remembered('collection').map((one) => one.name)).toEqual([]);

		takeDown();
		await openTheList(verbs({ already: {}, pick: async () => 'landed' }));
		rightPress('Amber');
		await settle();
		expect(remembered('collection').map((one) => one.name)).toEqual(['Amber']);
	});

	it('keeps the tick where the pick landed', async () => {
		await openTheList(verbs({ already: {}, pick: async () => 'landed' }));

		rightPress('Amber');
		await settle();

		expect(marks()).toEqual(['true', 'false', 'false']);
	});

	it('asks again what the files are on where only some of them went', async () => {
		let asked = 0;
		const already = async (): Promise<Record<string, OnAlready>> => {
			asked += 1;
			return asked === 1 ? {} : { 'c-amber': 'some' };
		};
		await openTheList(verbs({ already, pick: async () => 'partly' }));

		rightPress('Amber');
		await settle();
		await settle();

		expect(asked).toBe(2);
		expect(marks()).toEqual(['mixed', 'false', 'false']);
	});

	it('takes the picked mark off a plain row whose pick was refused', async () => {
		const PLAIN: Verb[] = [
			{
				id: 'collect',
				label: 'Collection',
				icon: 'box',
				run: () => {},
				pick: {
					kind: 'collection',
					plural: 'Collections',
					ask: ASKED,
					pick: async () => 'refused'
				}
			}
		];
		await openTheList(PLAIN);

		rightPress('Amber');
		await settle();

		const filled = [...document.querySelectorAll(ANY_ROW)].map(
			(row) => row.querySelector('.on-cell .bare')?.classList.contains('on') ?? false
		);
		expect(filled).toEqual([false, false, false]);
	});

	it('refuses the browser its own menu over a row', async () => {
		await openTheList(verbs({ already: {} }));

		expect(rightPress('Amber').defaultPrevented).toBe(true);
	});
});

describe('the two gestures', () => {
	beforeEach(() => {
		PICKED.mockClear();
	});

	it('acts on the one row and closes the menu on a LEFT press', async () => {
		await openTheList(verbs({ already: {} }));

		press('Amber');

		expect(PICKED).toHaveBeenCalledWith(['f1'], { id: 'c-amber', name: 'Amber' });
		expect(menuIsOpen()).toBe(false);
	});

	it('acts and stays up on Shift and a left press, which is the right press for a trackpad', async () => {
		await openTheList(verbs({ already: {} }));

		shiftPress('Amber');

		expect(PICKED).toHaveBeenCalledWith(['f1'], { id: 'c-amber', name: 'Amber' });
		expect(menuIsOpen()).toBe(true);
	});

	it('marks a plain row picked in this opening, where there is nothing to compare against', async () => {
		await openTheList();

		rightPress('Amber');

		const filled = [...document.querySelectorAll(ANY_ROW)].map(
			(row) => row.querySelector('.on-cell .bare')?.classList.contains('on') ?? false
		);
		expect(filled).toEqual([true, false, false]);
	});

	it('says at the foot what the second gesture is', async () => {
		await openTheList();

		expect(document.querySelector('.pick .hint')?.textContent?.trim()).toBe(
			'Right-click or Shift+click to select more than one'
		);
	});
});

describe('the box at the bottom', () => {
	const ROWS = [
		{ id: 't-amber', name: 'amber' },
		{ id: 't-blue', name: 'blue hour' },
		{ id: 't-dune', name: 'dune' }
	];

	const MANY = Array.from({ length: 61 }, (_, at) => ({
		id: `t${at}`,
		name: `person ${String(at).padStart(2, '0')}`
	}));

	async function openInline(
		over: { filterAt?: 'top' | 'bottom'; rows?: typeof ROWS } = {}
	): Promise<void> {
		takeDown();
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(Probe, {
			target: host,
			props: {
				ask: async (typed: string) => {
					const all = over.rows ?? ROWS;
					const page = pageFor(typed, all);
					return {
						choices: page.choices.slice(0, 10),
						more: Math.max(0, page.choices.length - 10)
					};
				},
				onpick: vi.fn(),
				oncreate: async (name: string) => ({ id: 't-made', name }),
				...(over.filterAt ? { filterAt: over.filterAt } : {})
			}
		});
		flushSync();
		host.querySelector('button')?.click();
		flushSync();
		await settle();
	}

	it('puts the box after the rows in the markup, not only below them', async () => {
		await openInline({ filterAt: 'bottom' });

		const pick = document.querySelector('.pick');
		const parts = [...(pick?.children ?? [])].map((one) => one.className.split(' ')[0]);
		expect(parts).toEqual(['list', 'narrowing', 'hint']);
		expect(document.querySelector('.narrowing')?.classList.contains('under')).toBe(true);
	});

	it('leaves the box at the top by default', async () => {
		await openInline();

		const pick = document.querySelector('.pick');
		const parts = [...(pick?.children ?? [])].map((one) => one.className.split(' ')[0]);
		expect(parts).toEqual(['narrowing', 'list', 'hint']);
	});

	it('keeps the box OUT of the scrolling region, so it is at the menu edge and not past the rows', async () => {
		await openInline({ filterAt: 'bottom', rows: MANY });

		const input = box();
		expect(input.closest('[data-scroll-area-viewport]')).toBeNull();
		expect(input.closest('.list')).toBeNull();
		const row = document.querySelector(ANY_ROW);
		expect(row?.closest('[data-scroll-area-viewport]')).not.toBeNull();
	});

	it('puts the ceiling line and the create row nearest the box, reading bottom-up', async () => {
		await openInline({ filterAt: 'bottom', rows: MANY });
		await type('person');

		const tail = [...document.querySelectorAll(`${ANY_ROW}, .pick .rest`)]
			.slice(-2)
			.map((one) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim());
		expect(tail[0]).toBe('51 more. Type to filter');
		expect(tail[1]).toBe('Create person');
	});

	it('walks UP into the rows when the box is under them', async () => {
		await openInline({ filterAt: 'bottom' });
		await type('b');

		const input = box();
		const keys: string[] = [];
		input.addEventListener('keydown', (event) => keys.push(event.key));
		input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();

		expect(keys).toEqual(['Enter', 'ArrowUp']);
	});
});

describe('the row that opens out', () => {
	afterEach(removeStyles);

	it("wears the menu row's own chevron, at the far end", async () => {
		await openTheList();
		const opener = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
			(row.textContent ?? '').includes('Collection')
		);
		const chevron = opener?.querySelector('.arrow') as HTMLElement;
		applyStyles(menuRow);

		expect(getComputedStyle(chevron).display).toBe('inline-flex');
		expect(getComputedStyle(chevron).marginInlineStart).toBe('auto');
	});
});

it("reads a choice's branch as words, with the space between them", async () => {
	const rows = [{ id: 'c-amber', name: 'Amber', within: 'Plants' }];
	await openTheList(verbs({ ask: async (typed) => pageFor(typed, rows) }));
	expect(document.querySelector('.within')?.textContent).toBe('in Plants');
});
