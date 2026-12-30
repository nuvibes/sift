// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, describe, expect, it, vi } from 'vitest';
import { shedToFit } from './whole';

const LEAST = ['.said', '.context', '.tally'];
const box = (top: number, bottom: number) => ({ top, bottom }) as DOMRect;

/* A card `has` high; its words are as high as the parts still shown, each 20, under a 40 head. */
function words(has: number, parts: string[] = ['context', 'said', 'tally']): HTMLElement {
	const card = document.createElement('div');
	card.className = 'card';
	const block = document.createElement('div');
	block.className = 'words';
	for (const name of parts) {
		const part = document.createElement('p');
		part.className = name;
		block.append(part);
	}
	card.append(block);
	document.body.append(card);
	card.getBoundingClientRect = () => box(0, has);
	block.getBoundingClientRect = () =>
		box(0, 40 + 20 * [...block.children].filter((one) => !one.hasAttribute('data-cut')).length);
	return block;
}

const cut = (block: HTMLElement) =>
	[...block.children].filter((one) => one.hasAttribute('data-cut')).map((one) => one.className);

let resized: (() => void) | null = null;

function observed(): { watching: Element[]; let_go: number } {
	const seen = { watching: [] as Element[], let_go: 0 };
	vi.stubGlobal(
		'ResizeObserver',
		class {
			constructor(run: () => void) {
				resized = run;
			}
			observe(one: Element) {
				seen.watching.push(one);
			}
			disconnect() {
				seen.let_go += 1;
			}
		}
	);
	return seen;
}

afterEach(() => {
	vi.unstubAllGlobals();
	document.body.replaceChildren();
	resized = null;
});

describe("a tile's words at the card's edge", () => {
	it('keeps every part that fits', () => {
		observed();
		const block = words(100);
		shedToFit(block, LEAST);
		expect(cut(block)).toEqual([]);
	});

	it('gives up the sentence first, and no more than it must', () => {
		observed();
		const block = words(80);
		shedToFit(block, LEAST);
		expect(cut(block)).toEqual(['said']);
	});

	it('then the context line, then the other figures', () => {
		observed();
		const block = words(60);
		shedToFit(block, LEAST);
		expect(cut(block)).toEqual(['context', 'said']);
		const least = words(40);
		shedToFit(least, LEAST);
		expect(cut(least)).toEqual(['context', 'said', 'tally']);
	});

	it('brings parts back when the card grows, and watches the card and the words', () => {
		const seen = observed();
		const block = words(60);
		const card = block.closest<HTMLElement>('.card')!;
		const kept = shedToFit(block, LEAST);
		expect(cut(block)).toEqual(['context', 'said']);
		card.getBoundingClientRect = () => box(0, 100);
		resized?.();
		expect(cut(block)).toEqual([]);
		expect(seen.watching).toEqual([card, block]);
		kept.destroy?.();
		expect(seen.let_go).toBe(1);
	});

	it('keeps a sentence that is all the card says to the lines its room holds, and never drops it', () => {
		observed();
		const LINE = 20;
		const block = words(1000, ['said']);
		block.classList.add('quiet');
		const sentence = block.firstElementChild as HTMLElement;
		sentence.style.lineHeight = `${LINE}px`;
		// Seven lines when nothing holds it to fewer.
		const drawn = () => LINE * Math.min(7, parseInt(kept()) || 7);
		const kept = () => block.style.getPropertyValue('--said-lines');
		sentence.getBoundingClientRect = () => ({ height: drawn() }) as DOMRect;
		block.getBoundingClientRect = () => box(0, drawn());
		const card = block.closest<HTMLElement>('.card')!;
		shedToFit(block, LEAST);
		expect(kept()).toBe('none');
		for (const [has, lines] of [
			[110, '5'],
			[138, '6'],
			[60, '3'],
			[10, '1'],
			[200, 'none']
		] as const) {
			card.getBoundingClientRect = () => box(0, has);
			resized?.();
			expect([has, kept(), cut(block)]).toEqual([has, lines, []]);
		}
	});

	it('gives up a sentence beside a figure whole, however few its lines', () => {
		observed();
		const block = words(40, ['said']);
		shedToFit(block, LEAST);
		expect(cut(block)).toEqual(['said']);
		expect(block.style.getPropertyValue('--said-lines')).toBe('');
	});

	it('sets the figure a step smaller only where its lines still run past the card', () => {
		observed();
		const block = words(100, ['headline', 'later']);
		const [first, last] = [...block.children] as HTMLElement[];
		const card = block.closest<HTMLElement>('.card')!;
		const stretched = (high: number) => {
			card.getBoundingClientRect = () => box(0, high);
			block.getBoundingClientRect = () => box(0, high);
		};
		first.getBoundingClientRect = () => box(0, 40);
		// The figure on two lines, and on one once it is smaller.
		last.getBoundingClientRect = () => box(40, block.hasAttribute('data-tight') ? 90 : 130);
		stretched(100);
		shedToFit(block, LEAST);
		expect(block.hasAttribute('data-tight')).toBe(true);
		resized?.();
		expect(block.hasAttribute('data-tight'), 'measured again, the same').toBe(true);
		stretched(200);
		resized?.();
		expect(block.hasAttribute('data-tight')).toBe(false);
	});

	it('does nothing where nothing may be given up', () => {
		const seen = observed();
		const block = words(40);
		shedToFit(block, []);
		expect(cut(block)).toEqual([]);
		expect(seen.watching).toEqual([]);
	});
});
