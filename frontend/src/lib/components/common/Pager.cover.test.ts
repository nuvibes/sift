import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Pager from './Pager.svelte';
import { phoneWidth } from './phone-width.svelte';
import { scrollingBody } from '$lib/components/shell/page-scroll';

let drawn: Record<string, unknown> | null = null;
let box: HTMLElement;
let release: (() => void) | null = null;
const onjump = vi.fn();

beforeEach(() => {
	onjump.mockReset();
	box = document.createElement('div');
	document.body.append(box);
	release = scrollingBody(box);
	box.scrollTop = 640;
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	release?.();
	release = null;
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

function draw(props: Partial<Record<string, unknown>> = {}): void {
	drawn = mount(Pager, {
		target: document.body,
		props: {
			offset: 24,
			shown: 24,
			total: 200,
			onfirst: vi.fn(),
			onprevious: vi.fn(),
			onnext: vi.fn(),
			onlast: vi.fn(),
			onjump,
			...props
		}
	}) as Record<string, unknown>;
	flushSync();
}

function button(label: string): HTMLButtonElement {
	const found = document.querySelector<HTMLButtonElement>(`button[aria-label$="${label}"]`);
	if (!found) throw new Error(`no button called ${label}`);
	return found;
}

function openBox(label: string): HTMLInputElement {
	button(label).click();
	flushSync();
	const input = document.querySelector<HTMLInputElement>('.jump input');
	if (!input) throw new Error('no jump box');
	return input;
}

function enter(input: HTMLInputElement, typed: string): void {
	input.value = typed;
	input.dispatchEvent(new Event('input', { bubbles: true }));
	input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
	flushSync();
}

describe('jumping to a position', () => {
	it('is called by where the page stands, then by what a press does', () => {
		draw();
		const where = button('Go to a position');
		const written = where.textContent!.replace(/\s+/g, ' ').trim();
		expect(where.getAttribute('aria-label')).toBe(`${written}. Go to a position`);
	});

	it('opens on the position the page starts at', () => {
		draw();
		expect(openBox('Go to a position').value).toBe('25');
		expect(document.querySelector('.where')).toBeNull();
	});

	it('goes to the position typed, at the top of its page, and puts the box away', () => {
		draw();
		enter(openBox('Go to a position'), '120');

		expect(onjump).toHaveBeenCalledExactlyOnceWith(120);
		expect(box.scrollTop).toBe(0);
		expect(document.querySelector('.jump')).toBeNull();
		expect(button('Go to a position').textContent).toContain('25-48');
	});

	it('stops at the last one there is', () => {
		draw();
		enter(openBox('Go to a position'), '9000');
		expect(onjump).toHaveBeenCalledExactlyOnceWith(200);
	});

	it('puts the box away unanswered when it is left', () => {
		draw();
		openBox('Go to a position').dispatchEvent(new FocusEvent('blur'));
		flushSync();

		expect(document.querySelector('.jump')).toBeNull();
		expect(onjump).not.toHaveBeenCalled();
		expect(box.scrollTop).toBe(640);
	});
});

describe('a pager with numbers', () => {
	it('marks the page it is on and goes to the first row of the one pressed', () => {
		draw({ perPage: 24 });
		expect(button('Show page 2').getAttribute('aria-current')).toBe('page');
		expect(button('Show page 3').hasAttribute('aria-current')).toBe(false);

		button('Show page 9').click();
		expect(onjump).toHaveBeenCalledExactlyOnceWith(193);
		expect(box.scrollTop).toBe(0);
	});

	it('asks for a page rather than a position, and lands on its first row', () => {
		draw({ perPage: 24 });
		const input = openBox('Choose a page');
		expect(input.value).toBe('2');

		enter(input, '4');
		expect(onjump).toHaveBeenCalledExactlyOnceWith(73);
		expect(document.querySelector('.jump')).toBeNull();
	});

	it('leaves the numbers out on a phone, and still takes a page', () => {
		phoneWidth.yes = true;
		draw({ perPage: 24 });
		expect(document.querySelector('.numbers')).toBeNull();
		expect(button('Choose a page')).toBeTruthy();
	});
});

describe('a pager with nothing to page', () => {
	it('says there is none only once the answer is in', () => {
		draw({ offset: 0, shown: 0, total: 0, noun: 'groups', loading: true });
		expect(button('Go to a position').textContent?.trim()).toBe('');
		unmount(drawn!);

		draw({ offset: 0, shown: 0, total: 0, noun: 'groups' });
		expect(button('Go to a position').textContent?.trim()).toBe('No groups');
	});
});

describe('a joined wall', () => {
	it('says only the position, and its jump leaves the scroll to the wall', () => {
		draw({ joined: true });
		expect(document.querySelector('.steps')).toBeNull();
		const where = document.querySelector<HTMLButtonElement>('.where')!;
		expect(where.textContent?.replace(/\s+/g, ' ')).toContain('25 to 48');
		expect([where.tagName, where.classList.contains('joined')]).toEqual(['BUTTON', true]);
		expect(where.querySelector('svg, .icon'), 'nothing says it opens').not.toBeNull();
		const input = openBox(where.getAttribute('aria-label') ?? '');
		input.value = '120';
		input.dispatchEvent(new Event('input', { bubbles: true }));
		input.dispatchEvent(new Event('change', { bubbles: true }));
		input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();
		expect(onjump).toHaveBeenCalledWith(120);
		expect(box.scrollTop).toBe(640);
	});

	it('is drawn as a press only there', () => {
		draw();
		const where = document.querySelector('.where')!;
		expect([where.classList.contains('joined'), where.querySelector('svg, .icon')]).toEqual([
			false,
			null
		]);
	});
});
