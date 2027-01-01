import { pressWithMouse } from '../../../test-setup';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import Select from './Select.svelte';
import { fromBar } from '$lib/shell/motion.svelte';

vi.mock('$lib/shell/motion.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/shell/motion.svelte')>();
	return { ...real, fromBar: vi.fn(real.fromBar) };
});
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import source from './Select.svelte?raw';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { SelectOption } from './Select.svelte';

let showing: Record<string, unknown> | null = null;
let host: HTMLElement;

const OPTIONS = [
	{ value: '', label: 'Default' },
	{ value: 't1', label: 'Sweden' }
];

function show(props: Record<string, unknown>) {
	host = document.createElement('div');
	document.body.append(host);
	showing = mount(Select, {
		target: host,
		props: { options: OPTIONS, label: 'Way out', ...props }
	});
	flushSync();
}

function everything(): string {
	return document.body.textContent ?? '';
}

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

function open() {
	const trigger = host.querySelector<HTMLElement>('.ui-select');
	pressWithMouse(trigger);
	flushSync();
}

function pick(label: string) {
	const item = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.textContent?.trim() === label
	);
	expect(item, `no row labelled ${label}`).toBeTruthy();
	pressWithMouse(item);
	flushSync();
}

afterEach(() => {
	if (showing) unmount(showing);
	showing = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe('the option meaning no answer', () => {
	it('says its label rather than drawing a blank control', () => {
		show({ value: '' });

		expect(host.textContent).toContain('Default');
	});

	it('is offered in the list beside the real choices', () => {
		show({ value: 't1' });
		open();

		expect(everything()).toContain('Default');
		expect(everything()).toContain('Sweden');
	});

	it('tells the caller the empty string, never the stand-in it uses inside', () => {
		let told: string | null = null;
		show({ value: 't1', onValueChange: (next: string) => (told = next) });
		open();
		pick('Default');

		expect(told).toBe('');
	});

	it('moves the control off what was chosen before', () => {
		show({ value: 't1' });
		open();
		pick('Default');

		expect(host.textContent).toContain('Default');
		expect(host.textContent).not.toContain('Sweden');
	});
});

describe('an empty value with no option answering to it', () => {
	const REAL_ONLY = [
		{ value: 't1', label: 'Sweden' },
		{ value: 't2', label: 'Norway' }
	];

	it('draws the placeholder rather than an internal stand-in', () => {
		show({ options: REAL_ONLY, value: '', placeholder: 'Pick a country' });

		expect(host.textContent).toContain('Pick a country');
		expect(everything()).not.toContain('no answer was chosen');
	});

	it('never puts the stand-in on screen, placeholder or not', () => {
		show({ options: REAL_ONLY, value: '' });
		open();

		expect(everything()).not.toContain('no answer was chosen');
	});
});

describe('an ordinary option', () => {
	it('is reported by its own value', () => {
		let told: string | null = null;
		show({ value: '', onValueChange: (next: string) => (told = next) });
		open();
		pick('Sweden');

		expect(told).toBe('t1');
		expect(host.textContent).toContain('Sweden');
	});
});

describe('a list hanging from the top bar', () => {
	it('comes out from under the bar, and still chooses', () => {
		vi.mocked(fromBar).mockClear();
		let told: string | null = null;
		show({ value: '', fromTheBar: true, onValueChange: (next: string) => (told = next) });
		open();

		expect(document.querySelector('.ui-select-content.from-bar')).not.toBeNull();
		expect(vi.mocked(fromBar)).toHaveBeenCalled();
		pick('Sweden');
		expect(told).toBe('t1');
	});

	it('and a list anywhere else rises as a small surface', () => {
		vi.mocked(fromBar).mockClear();
		show({ value: '' });
		open();

		expect(document.querySelector('.ui-select-content')).not.toBeNull();
		expect(document.querySelector('.ui-select-content.from-bar')).toBeNull();
		expect(vi.mocked(fromBar)).not.toHaveBeenCalled();
	});
});

describe('the box that narrows a long list', () => {
	function many(count: number) {
		return Array.from({ length: count }, (_, index) => ({
			value: `f${index}`,
			label: `Folder ${index}`
		}));
	}

	function narrower(): HTMLInputElement | null {
		return document.querySelector('.ui-select-filter input');
	}

	it('appears on its own once the list is longer than the threshold', () => {
		show({ options: many(11), value: 'f0' });
		open();

		expect(narrower()).toBeTruthy();
	});

	it('stays away on a list short enough to read', () => {
		show({ options: many(10), value: 'f0' });
		open();

		expect(narrower()).toBeNull();
	});

	it('is NOT drawn on a short list even where the caller asks for it', () => {
		show({ options: many(3), value: 'f0', searchable: true });
		open();

		expect(narrower()).toBeNull();
	});

	it('is kept away where the caller says so, however long the list is', () => {
		show({ options: many(40), value: 'f0', searchable: false });
		open();

		expect(narrower()).toBeNull();
	});

	it('narrows the rows to what was typed', () => {
		show({ options: many(11), value: 'f0' });
		open();

		const box = narrower();
		expect(box).toBeTruthy();
		if (box) {
			box.value = 'Folder 7';
			box.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		}

		const rows = [...document.querySelectorAll('.ui-select-item')].map((one) =>
			one.textContent?.trim()
		);
		expect(rows).toEqual(['Folder 7']);
	});

	it('empties the box on the first Escape and closes the list on the second', () => {
		show({ options: many(11), value: 'f0' });
		open();

		const box = narrower();
		expect(box).toBeTruthy();
		if (!box) return;
		box.focus();
		box.value = 'Folder 7';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();

		const escape = () => {
			const target = narrower();
			target?.dispatchEvent(
				new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
			);
			flushSync();
		};
		const expanded = () =>
			host.querySelector('.ui-select')?.getAttribute('aria-expanded') ?? 'missing';

		escape();
		expect(narrower()?.value).toBe('');
		expect(document.querySelectorAll('.ui-select-item')).toHaveLength(11);
		expect(expanded()).toBe('true');

		escape();
		expect(expanded()).toBe('false');
	});
});

describe('a list longer than the box', () => {
	function many(count: number) {
		return Array.from({ length: count }, (_, index) => ({
			value: `f${index}`,
			label: `Folder ${index}`
		}));
	}

	function theScrollingBox(): HTMLElement {
		const box = document.querySelector<HTMLElement>(
			'.ui-select-content [data-scroll-area-viewport]'
		);
		expect(box, 'the rows are not inside the shared scrolling region').toBeTruthy();
		return box as HTMLElement;
	}

	function measuring(box: HTMLElement, at: number) {
		for (const [name, value] of [
			['scrollHeight', 400],
			['clientHeight', 200],
			['scrollTop', at]
		] as const) {
			Object.defineProperty(box, name, { value, configurable: true });
		}
		box.dispatchEvent(new Event('scroll'));
		flushSync();
	}

	function arrows(): string[] {
		const root = document.querySelector('.ui-select-content .scroll-root');
		const children = [...(root?.children ?? [])];
		const viewport = children.findIndex((one) => one.hasAttribute('data-scroll-area-viewport'));
		return children
			.filter((one) => one.classList.contains('scroll-nudge'))
			.map((one) => (children.indexOf(one) < viewport ? 'up' : 'down'));
	}

	it('puts its rows in the shared scrolling region', () => {
		show({ options: many(40), value: 'f0' });
		open();

		expect(theScrollingBox().querySelectorAll('.ui-select-item').length).toBeGreaterThan(0);
	});

	it('offers a way down at the top and a way up at the bottom', () => {
		show({ options: many(40), value: 'f0' });
		open();
		const box = theScrollingBox();

		measuring(box, 0);
		expect(arrows()).toEqual(['down']);

		measuring(box, 100);
		expect(arrows()).toEqual(['up', 'down']);

		measuring(box, 200);
		expect(arrows()).toEqual(['up']);
	});

	it('offers neither on a list that fits', () => {
		show({ options: many(40), value: 'f0' });
		open();
		const box = theScrollingBox();

		Object.defineProperty(box, 'scrollHeight', { value: 200, configurable: true });
		Object.defineProperty(box, 'clientHeight', { value: 200, configurable: true });
		box.dispatchEvent(new Event('scroll'));
		flushSync();

		expect(arrows()).toEqual([]);
	});
});

describe('a list whose names repeat', () => {
	it('draws the quiet phrase that tells two rows apart', () => {
		show({
			options: [
				{ value: '1', label: 'Images', detail: 'Juniper/2025' },
				{ value: '2', label: 'Images', detail: 'Kestrel' }
			]
		});
		open();

		const details = [...document.querySelectorAll('.ui-select-item-detail')].map((one) =>
			one.textContent?.trim()
		);
		expect(details).toEqual(['Juniper/2025', 'Kestrel']);
		const labels = [...document.querySelectorAll('.ui-select-item-label')].map((one) =>
			one.textContent?.trim()
		);
		expect(labels).toEqual(['Images', 'Images']);
	});

	it('draws no phrase at all for an option that has none', () => {
		show({ options: [{ value: '1', label: 'Sift Downloads' }] });
		open();

		expect(document.querySelectorAll('.ui-select-item-detail')).toHaveLength(0);
	});
});

describe('a row with a second line', () => {
	it('draws the note under the name, as its own line, and never beside it', () => {
		show({
			options: [
				{ value: 'a', label: 'Newest first' },
				{ value: 'b', label: 'Similarity', note: 'needs a file to compare with', disabled: true }
			]
		});
		open();

		const notes = [...document.querySelectorAll('.ui-select-item-note')];
		expect(notes.map((one) => one.textContent?.trim())).toEqual(['needs a file to compare with']);
		const text = notes[0]?.parentElement;
		expect(text?.classList.contains('noted')).toBe(true);
		expect(text?.firstElementChild?.textContent?.trim()).toBe('Similarity');
		expect(text?.lastElementChild).toBe(notes[0]);
		expect(document.querySelectorAll('.ui-select-item-detail')).toHaveLength(0);
	});

	it('takes the row width and adds none, so the list is one width whichever rows carry a note', () => {
		const rule = /\.ui-select-item-note\s*\{([^}]*)\}/.exec(source)?.[1] ?? '';
		expect(rule).toMatch(/inline-size:\s*0;/);
		expect(rule).toMatch(/min-inline-size:\s*100%;/);
		expect(rule).toMatch(/white-space:\s*normal;/);
	});

	it('hangs from the top bar at the bar width, so a note keeps to one line on every wall', () => {
		const rule = /:global\(\.ui-select-content\.from-bar\)\s*\{([^}]*)\}/.exec(source)?.[1] ?? '';
		expect(rule).toMatch(/min-inline-size:\s*max\([^;]*var\(--menu-bar-width\)\);/);
		const tokens = readFileSync(
			resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..', 'app.css'),
			'utf8'
		);
		expect(tokens).toMatch(/--menu-bar-width:\s*240px;/);
	});
});

describe('a row that says more when pointed at', () => {
	const PAIR = [
		{ value: 'side_by_side', label: '1x2 (P)', tooltip: 'Portrait' },
		{ value: 'grid', label: '2x2' }
	];

	it('shows its words beside the row, and keeps the row its own name', async () => {
		show({ options: PAIR });
		open();

		const rows = [...document.querySelectorAll<HTMLElement>('.ui-select-item')];
		rows[0]
			.querySelector('.wrap')
			?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('Portrait');
		});
		expect(rows[0].textContent?.trim()).toBe('1x2 (P)');
	});

	it('shows them for the row the keyboard highlights, and gives way to the pointer', async () => {
		show({ options: PAIR, value: 'grid' });
		open();
		const list = host.querySelector<HTMLElement>('.ui-select')!;
		const pair = () => document.querySelector('.ui-select-item')!;
		for (const key of ['ArrowDown', 'Home']) {
			list.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
			flushSync();
		}
		expect(pair().hasAttribute('data-highlighted'), 'the arrows never reached the row').toBe(true);
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('Portrait');
		});

		window.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		flushSync();
		expect(document.querySelector('[role="tooltip"]'), 'held up under a moving pointer').toBeNull();
	});

	it('draws nothing extra on a row without one', () => {
		show({ options: PAIR });
		open();

		const rows = [...document.querySelectorAll('.ui-select-item')];
		expect(rows.map((one) => one.querySelector('.wrap') !== null)).toEqual([true, false]);
	});
});

describe('a list whose words have to be looked at rather than read', () => {
	const optionLabel = createRawSnippet((option: () => SelectOption) => ({
		render: () => `<span class="dressed">${option().label}</span>`
	}));

	it("draws the caller's own words on every row", () => {
		show({ optionLabel });
		open();

		const dressed = [...document.querySelectorAll('.ui-select-item .dressed')].map((one) =>
			one.textContent?.trim()
		);
		expect(dressed).toEqual(['Default', 'Sweden']);
	});

	it('draws them on the trigger as well, for the option that is chosen', () => {
		show({ optionLabel, value: 't1' });

		expect(host.querySelector('.ui-select-value .dressed')?.textContent?.trim()).toBe('Sweden');
	});

	it('leaves the trigger to the primitive while nothing is chosen', () => {
		show({ optionLabel, value: undefined, placeholder: 'Pick one' });

		expect(host.querySelector('.ui-select-value .dressed')).toBeNull();
		expect(host.querySelector('.ui-select-value')?.textContent?.trim()).toBe('Pick one');
	});
});

describe('a row that is a press rather than an answer', () => {
	const WITH_A_PRESS: SelectOption[] = [
		{ value: 'newest', label: 'Newest first' },
		{ value: 'random', label: 'Random' },
		{ value: 'again', label: 'Shuffle again', action: true }
	];

	function withAPress(props: Record<string, unknown> = {}) {
		show({ options: WITH_A_PRESS, value: 'random', ...props });
	}

	it('fires every time it is pressed, not only the first', () => {
		const pressed: string[] = [];
		withAPress({ onAction: (next: string) => pressed.push(next) });

		for (let time = 0; time < 3; time++) {
			open();
			pick('Shuffle again');
		}

		expect(pressed).toEqual(['again', 'again', 'again']);
	});

	it('leaves the chosen value where it was, so the control still says it', () => {
		const chosen: string[] = [];
		withAPress({ onValueChange: (next: string) => chosen.push(next) });
		open();
		pick('Shuffle again');

		expect(chosen).toEqual([]);
		expect(host.textContent).toContain('Random');
		expect(host.textContent).not.toContain('Shuffle again');
	});

	it('never wears the tick, however often it is pressed', () => {
		withAPress();
		open();
		pick('Shuffle again');
		open();

		const marked = [...document.querySelectorAll('.ui-select-item')]
			.filter((one) => one.hasAttribute('data-selected'))
			.map((one) => one.getAttribute('data-value'));
		expect(marked).toEqual(['random']);
	});

	it('leaves an ordinary row on the same list working as it always did', () => {
		const chosen: string[] = [];
		withAPress({ onValueChange: (next: string) => chosen.push(next) });
		open();
		pick('Newest first');

		expect(chosen).toEqual(['newest']);
	});
});

describe('the width of the closed control', () => {
	afterEach(removeStyles);

	const sizers = () =>
		[...host.querySelectorAll<HTMLElement>('.ui-select-sizer')].map((one) => ({
			words: one.dataset.words,
			hidden: one.getAttribute('aria-hidden')
		}));

	it('holds every answer unseen beside the chosen one, so the widest decides it', () => {
		show({
			options: [
				{ value: 'fast', label: 'Fast' },
				{ value: 'thorough', label: 'Thorough' },
				{ value: 'again', label: 'Shuffle again', action: true }
			],
			value: 'fast',
			placeholder: 'Pick one'
		});

		expect(sizers()).toEqual([
			{ words: 'Fast', hidden: 'true' },
			{ words: 'Thorough', hidden: 'true' },
			{ words: 'Pick one', hidden: 'true' }
		]);
		expect(host.querySelector('.ui-select-value')?.textContent?.trim()).toBe('Fast');
		expect(host.querySelector('.ui-select')?.textContent).not.toContain('Thorough');
	});

	it('is as wide as the words a column of choosers hands it, as well as its own', () => {
		show({
			options: [
				{ value: 'fast', label: 'Fast' },
				{ value: 'thorough', label: 'Thorough' }
			],
			value: 'fast',
			sizeTo: ['Every week on a quiet night', 'Fast', 'Every week on a quiet night']
		});

		expect(sizers().map((one) => one.words)).toEqual([
			'Fast',
			'Thorough',
			'Every week on a quiet night',
			'Fast'
		]);
		expect(sizers().every((one) => one.hidden === 'true')).toBe(true);
		expect(host.querySelector('.ui-select')?.textContent).not.toContain('quiet night');
	});

	it('stacks them in one cell, unseen, and never wider than the place it sits', () => {
		show({ value: 't1' });
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		applyStyles(source, host.querySelector('.ui-select-answers'));

		expect(getComputedStyle(trigger).maxInlineSize).toBe('100%');
		expect(getComputedStyle(trigger).inlineSize).toBe('auto');
		expect(getComputedStyle(host.querySelector('.ui-select-answers')!).display).toBe('grid');
		const sizer = host.querySelector<HTMLElement>('.ui-select-sizer')!;
		expect(getComputedStyle(sizer).visibility).toBe('hidden');
		expect(getComputedStyle(sizer).gridArea).toContain('1 / 1');
		expect(getComputedStyle(host.querySelector('.ui-select-value')!).gridArea).toContain('1 / 1');
	});

	it('is the field height, with no block padding to push it past a press beside it', () => {
		show({ value: 't1' });
		const trigger = host.querySelector<HTMLElement>('.ui-select')!;
		applyStyles(source, host.querySelector('.ui-select-answers'));

		const drawn = getComputedStyle(trigger);
		expect(drawn.minBlockSize).toBe('var(--control-height)');
		expect(drawn.paddingTop).toBe('0');
		expect(drawn.paddingBottom).toBe('0');
	});

	it('sizes a long list by its chosen answer rather than a hidden copy of every row', () => {
		const many = Array.from({ length: 11 }, (_, at) => ({ value: `v${at}`, label: `Row ${at}` }));
		show({ options: many, value: 'v0' });

		expect(host.querySelectorAll('.ui-select-sizer')).toHaveLength(0);
	});
});

describe('a chooser a form refuses', () => {
	const RULE =
		/:global\((\.ui-select\[data-invalid\])\)\s*\{[^}]*border-color:\s*var\(--sift-bad-text\)/;

	it('wears the mark its red border is drawn by', () => {
		const selector = RULE.exec(source)?.[1];
		expect(selector, 'the red border rule').toBeTruthy();
		show({ value: 't1', invalid: true });
		const trigger = host.querySelector<HTMLElement>('.ui-select');
		expect(trigger?.matches(selector as string)).toBe(true);
		expect(trigger?.getAttribute('aria-invalid')).toBe('true');
	});

	it('and an accepted one does not', () => {
		show({ value: 't1' });
		const trigger = host.querySelector<HTMLElement>('.ui-select');
		expect(trigger?.hasAttribute('data-invalid')).toBe(false);
		expect(trigger?.hasAttribute('aria-invalid')).toBe(false);
	});
});

describe("the closed control's name", () => {
	function nameOf(control: Element | null): string {
		const ids = control?.getAttribute('aria-labelledby')?.split(' ') ?? [];
		return ids
			.map((one) => document.getElementById(one)?.textContent?.replace(/\s+/g, ' ').trim() ?? '')
			.join(' ');
	}

	it('is its label and then what it holds', () => {
		show({ value: 't1' });
		expect(nameOf(host.querySelector('.ui-select'))).toBe('Way out Sweden');
	});

	it("is a field's label and then what it holds", () => {
		const label = document.createElement('label');
		label.htmlFor = 'way-out';
		label.textContent = 'Download folder';
		document.body.append(label);
		show({ value: 't1', label: undefined, id: 'way-out' });
		expect(nameOf(host.querySelector('.ui-select'))).toBe('Download folder Sweden');
		label.remove();
	});
});

it('opens a list whose choices carry notes no narrower than a menu, however short its control', () => {
	expect(source).toMatch(
		/\.ui-select-content:has\(\.ui-select-item-note\)\) \{\s*min-inline-size: max\(var\(--bits-select-anchor-width\), var\(--menu-bar-width\)\);/
	);
});

describe('where the list opens', () => {
	const WINDOW = { width: 2000, height: 1200 };
	const PANEL = { x: 300, y: 50, width: 1200, height: 1000 };
	const LIST = { width: 240, height: 110 };
	const CLEAR = 8;
	const undo: (() => void)[] = [];

	function sized(on: object, sizes: Record<string, number>): void {
		for (const [name, value] of Object.entries(sizes)) {
			const was = Object.getOwnPropertyDescriptor(on, name);
			Object.defineProperty(on, name, { configurable: true, get: () => value });
			undo.push(() =>
				was ? Object.defineProperty(on, name, was) : delete (on as Record<string, unknown>)[name]
			);
		}
	}

	afterEach(() => {
		for (const one of undo.splice(0).reverse()) one();
	});

	async function placed(panel: 'panel' | 'page', x: number, y: number) {
		sized(document.documentElement, { clientWidth: WINDOW.width, clientHeight: WINDOW.height });
		show({ value: 't1' });
		if (panel === 'panel') {
			host.setAttribute('aria-modal', 'true');
			const { width, height } = PANEL;
			sized(host, {
				clientWidth: width,
				clientHeight: height,
				offsetWidth: width,
				offsetHeight: height
			});
			host.getBoundingClientRect = () => new DOMRect(PANEL.x, PANEL.y, PANEL.width, PANEL.height);
		}
		const control = host.querySelector('.ui-select')!;
		control.getBoundingClientRect = () => new DOMRect(x, y, 100, 32);
		control.getClientRects = () => [new DOMRect(x, y, 100, 32)] as unknown as DOMRectList;
		sized(HTMLElement.prototype, { offsetWidth: LIST.width, offsetHeight: LIST.height });
		open();
		return await vi.waitFor(() => {
			const list = document.querySelector<HTMLElement>('[data-bits-floating-content-wrapper]');
			const at = list?.style.transform.match(/^translate\((-?[\d.]+)px, (-?[\d.]+)px\)$/);
			expect(at, 'the list was never placed').toBeTruthy();
			const [left, top] = [Number(at![1]), Number(at![2])];
			return { left, top, right: left + LIST.width, bottom: top + LIST.height };
		});
	}

	it('keeps inside the right edge of the panel its control stands in', async () => {
		const box = await placed('panel', 1390, 400);
		expect(box.right).toBe(PANEL.x + PANEL.width - CLEAR);
		expect(box.top).toBeGreaterThan(400);
	});

	it('opens upward rather than past the foot of its panel', async () => {
		const box = await placed('panel', 1390, 1000);
		expect(box.bottom).toBeLessThanOrEqual(1000);
	});

	it('keeps inside the window where there is no panel', async () => {
		const box = await placed('page', 1890, 400);
		expect(box.right).toBe(WINDOW.width - CLEAR);
	});
});
