/* Where a settings page's second column starts. The heights are given: jsdom lays nothing out. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { fillColumns, MAX_SHORT } from './columns';

let wide = true;
let resized: () => void;
let undo: (() => void) | undefined;

beforeEach(() => {
	wide = true;
	vi.stubGlobal('requestAnimationFrame', (run: () => void) => (run(), 1));
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(run: () => void) {
				resized = run;
			}
			observe() {}
			disconnect() {}
		}
	);
	const real = window.getComputedStyle.bind(window);
	vi.spyOn(window, 'getComputedStyle').mockImplementation((one) => {
		const style = real(one);
		const across = one.matches('.settings-title, .across-columns');
		return {
			columnCount: wide ? '2' : 'auto',
			columnGap: '64px',
			columnSpan: across ? 'all' : 'none',
			display: style.display
		} as unknown as CSSStyleDeclaration;
	});
});

afterEach(() => {
	undo?.();
	undo = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

/** A page of blocks one under another, each as tall as said: a name is a group's heading. */
function page(...blocks: [string, number][]): HTMLElement {
	const one = document.createElement('div');
	one.dataset.section = 'here';
	lay(one, blocks);
	document.body.append(one);
	undo = fillColumns(one);
	resized();
	return one;
}

function lay(one: HTMLElement, blocks: [string, number][]): void {
	one.innerHTML = '';
	let at = 0;
	const box = (part: HTMLElement, top: number, tall: number) => {
		part.getBoundingClientRect = () => new DOMRect(0, top, 600, tall);
		Object.defineProperty(part, 'offsetHeight', { configurable: true, value: tall });
	};
	for (const [name, tall] of [['title', 40] as [string, number], ...blocks]) {
		const part = document.createElement('div');
		part.className =
			name === 'title' ? 'settings-title' : name === 'cards' ? 'across-columns' : 'section-heading';
		part.innerHTML = name === 'rows' ? '' : `<h2>${name}</h2>`;
		if (name === 'rows') part.className = 'rows';
		box(part, at, tall);
		for (const words of part.querySelectorAll('h2')) box(words, at, 20);
		at += tall;
		one.append(part);
	}
	box(one, 0, at);
}

const start = (one: HTMLElement) => one.querySelector('[data-column-start]');

it('starts the second column at the heading that evens the two best', () => {
	expect(start(page(['a', 100], ['b', 100], ['c', 300], ['d', 250]))?.textContent).toBe('d');
	expect(start(page(['a', 400], ['b', 100], ['c', 300]))?.textContent).toBe('b');
});

it('stands the longer column first, though a later start leaves the two less even', () => {
	expect(start(page(['a', 400], ['b', 1300], ['c', 200]))?.textContent).toBe('c');
	expect(start(page(['a', 300], ['b', 300 + MAX_SHORT], ['c', 0]))?.textContent).toBe('b');
	expect(start(page(['a', 300], ['b', 301 + MAX_SHORT], ['c', 60]))?.textContent).toBe('c');
});

it('evens the two best where every start leaves the longer column second', () => {
	expect(start(page(['a', 300], ['b', 800]))?.textContent).toBe('b');
});

it('opens under a rule only below something that stands across both', () => {
	const plain = page(['a', 100], ['b', 100]);
	expect(start(plain)?.getAttribute('data-column-start')).toBe('plain');
	undo?.();
	const under = page(['cards', 300], ['a', 100], ['b', 100]);
	expect(start(under)?.getAttribute('data-column-start')).toBe('ruled');
	expect(start(under)?.textContent).toBe('b');
});

it('counts rows before the first heading as a column, and keeps one group in one', () => {
	expect(start(page(['rows', 200], ['b', 100]))?.textContent).toBe('b');
	undo?.();
	const single = page(['a', 300]);
	single.append(Object.assign(document.createElement('div'), { className: 'ruled-row' }));
	resized();
	expect(start(single)).toBeNull();
	expect(single.hasAttribute('data-one-column')).toBe(true);
});

it('keeps rows with no heading in one column, and says nothing of a page still loading', () => {
	const loading = page(['rows', 200]);
	expect(loading.hasAttribute('data-one-column')).toBe(false);
	loading.querySelector('.rows')!.className = 'ruled-row';
	resized();
	expect(loading.hasAttribute('data-one-column')).toBe(true);
});

it('holds its place from the first press, until another section is drawn', () => {
	const one = page(['a', 100], ['b', 100], ['c', 100]);
	const held = start(one);
	one.dispatchEvent(new Event('pointerdown'));
	one.querySelector<HTMLElement>('.section-heading')!.getBoundingClientRect = () =>
		new DOMRect(0, 0, 600, 900);
	resized();
	expect(start(one)).toBe(held);

	one.dataset.section = 'there';
	lay(one, [
		['x', 100],
		['y', 100]
	]);
	resized();
	expect(start(one)?.textContent).toBe('y');
});

it('marks nothing where the page is one column', () => {
	const one = page(['a', 100], ['b', 100]);
	wide = false;
	resized();
	expect(start(one)).toBeNull();
	expect(one.hasAttribute('data-one-column')).toBe(false);
});
