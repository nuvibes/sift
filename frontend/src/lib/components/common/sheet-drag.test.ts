/* A phone's sheet under the finger: two heights, a drag between them, and the drag that closes. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { motion } from '$lib/shell/motion.svelte';
import { sheetDrag } from './sheet-drag';

/* jsdom lays nothing out: a sheet is as tall as what it holds, up to its ceiling. */
const WINDOW = 800;
let holds = 700;

let sheet: HTMLElement;
let head: HTMLElement;
let row: HTMLElement;
let field: HTMLInputElement;
let close: ReturnType<typeof vi.fn<() => void>>;
let animate: ReturnType<typeof vi.fn>;
let stop: void | (() => void);
let clock = 0;

function blockOf(node: HTMLElement): number {
	const said = node.style.maxBlockSize;
	if (said.startsWith('max(')) return Math.min(holds, WINDOW / 2);
	return said ? Math.min(holds, Number.parseFloat(said)) : holds;
}

beforeEach(() => {
	holds = 700;
	clock = 0;
	vi.useFakeTimers();
	vi.stubGlobal('innerHeight', WINDOW);
	document.body.innerHTML =
		'<div class="s"><div class="h"><button>Close</button></div><p>Row</p><input /></div>';
	sheet = document.querySelector('.s')!;
	head = document.querySelector('.h')!;
	row = document.querySelector('p')!;
	field = document.querySelector('input')!;
	close = vi.fn<() => void>();
	animate = vi.fn();
	sheet.animate = animate as unknown as typeof sheet.animate;
	sheet.getBoundingClientRect = () => ({ height: blockOf(sheet) }) as DOMRect;
	Object.defineProperty(sheet, 'offsetHeight', { get: () => blockOf(sheet) });
});

afterEach(() => {
	stop?.();
	motion.preference = 'full';
	vi.unstubAllGlobals();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function opens(says: { live?: boolean; half?: boolean } = {}): void {
	stop = sheetDrag(() => ({ live: true, half: false, close, ...says }))(head);
}

function finger(type: string, target: Element, y: number, more: PointerEventInit = {}): Event {
	const event = new PointerEvent(type, {
		bubbles: true,
		cancelable: true,
		pointerType: 'touch',
		isPrimary: true,
		pointerId: 1,
		clientX: 100,
		clientY: y,
		...more
	});
	Object.defineProperty(event, 'timeStamp', { value: clock });
	target.dispatchEvent(event);
	return event;
}

/** Slowly, so it is a drag; `quick` makes it a flick. */
function drag(target: Element, dy: number, { quick = false, back = 0 } = {}): Event {
	finger('pointerdown', target, 400);
	finger('pointermove', target, 400 + dy + back);
	clock += quick ? 100 : 2000;
	return finger('pointerup', target, 400 + dy);
}

const at = () => sheet.dataset.sheetAt ?? 'full';

describe('sheetDrag', () => {
	it('opens at half where it is asked and there is more, and whole otherwise', () => {
		opens({ half: true });
		expect(at()).toBe('half');
		expect(sheet.style.maxBlockSize).toBe('max(50dvh, 320px)');
		stop?.();
		opens();
		expect(at()).toBe('full');
		stop?.();
		holds = 300;
		opens({ half: true });
		expect(at()).toBe('full');
	});

	it('comes up with a finger anywhere on it at half, and presses nothing', () => {
		opens({ half: true });
		const pressed = vi.fn();
		row.addEventListener('click', pressed);
		const lifted = drag(row, -250);
		expect(at()).toBe('full');
		expect(sheet.style.maxBlockSize).toBe('');
		expect(lifted.defaultPrevented).toBe(true);
		expect(animate).toHaveBeenCalledOnce();
		row.click();
		expect(pressed).not.toHaveBeenCalled();
		vi.runAllTimers();
		row.click();
		expect(pressed).toHaveBeenCalledOnce();
	});

	it('follows the finger: shorter down to half, then lower', () => {
		opens();
		finger('pointerdown', head, 100);
		finger('pointermove', head, 200);
		expect(sheet.style.maxBlockSize).toBe('600px');
		expect(sheet.style.translate).toBe('0 0px');
		finger('pointermove', head, 450);
		expect(sheet.style.maxBlockSize).toBe('400px');
		expect(sheet.style.translate).toBe('0 50px');
	});

	it('closes past a third, slowly or not', () => {
		opens();
		drag(head, 240);
		expect(close).toHaveBeenCalledOnce();
	});

	it('steps down to half short of a third, and back up where it was hardly moved', () => {
		opens();
		drag(head, 200);
		expect(at()).toBe('half');
		drag(head, -20);
		expect(at()).toBe('half');
		drag(head, 60, { quick: true });
		expect(close).toHaveBeenCalledOnce();
		stop?.();
		opens();
		drag(head, 40);
		expect(at()).toBe('full');
	});

	it('answers a flick: up is whole, down is half and then away', () => {
		opens({ half: true });
		drag(row, -60, { quick: true });
		expect(at()).toBe('full');
		drag(head, 60, { quick: true });
		expect(at()).toBe('half');
		expect(close).not.toHaveBeenCalled();
	});

	it('stays for a finger that changed its mind', () => {
		opens();
		drag(head, 250, { back: 100 });
		expect(close).not.toHaveBeenCalled();
	});

	it('has one height where it fits, and goes back to it', () => {
		holds = 300;
		opens();
		drag(head, 60);
		expect(at()).toBe('full');
		expect(sheet.style.translate).toBe('');
		drag(head, 60, { quick: true });
		expect(close).toHaveBeenCalledOnce();
	});

	it('keeps the ceiling its owner gave it', () => {
		sheet.style.maxBlockSize = '600px';
		opens();
		drag(head, 30);
		expect(sheet.style.maxBlockSize).toBe('600px');
	});

	it('leaves the content to scroll at its full height, and presses, fields and strokes across', () => {
		opens();
		drag(row, 300);
		drag(head.querySelector('button')!, 300);
		finger('pointerdown', head, 100);
		finger('pointermove', head, 110, { clientX: 200 });
		finger('pointerup', head, 500);
		finger('pointerdown', head, 100, { pointerType: 'mouse' });
		finger('pointerup', head, 500, { pointerType: 'mouse' });
		stop?.();
		opens({ half: true });
		drag(field, 300);
		drag(row, 5);
		expect(close).not.toHaveBeenCalled();
	});

	it('goes back where it was when the browser takes the finger', () => {
		opens({ half: true });
		finger('pointerdown', row, 400);
		finger('pointermove', row, 300);
		finger('pointercancel', row, 300);
		expect(at()).toBe('half');
		stop?.();
		opens();
		finger('pointerdown', head, 400);
		finger('pointermove', head, 460);
		finger('pointercancel', head, 460);
		expect(at()).toBe('full');
		finger('pointercancel', head, 460);
		expect(sheet.style.translate).toBe('');
	});

	it('goes up for a field that is typed in', () => {
		opens({ half: true });
		row.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
		expect(at()).toBe('half');
		field.dispatchEvent(new FocusEvent('focusin', { bubbles: true }));
		expect(at()).toBe('full');
	});

	it('does not travel under reduced motion', () => {
		motion.preference = 'reduce';
		opens();
		drag(head, 200);
		expect(at()).toBe('half');
		expect(animate).not.toHaveBeenCalled();
	});

	it('takes no finger on its way out, nor without a sheet', () => {
		opens({ live: false });
		drag(head, 300);
		expect(close).not.toHaveBeenCalled();
		expect(
			sheetDrag(() => ({ live: true, half: false, close }))(document.createElement('div'))
		).toBeUndefined();
	});
});
