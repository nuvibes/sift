/*
 * A panel opened by pointing goes away when the pointer leaves it, after a pick inside it as well
 * as before one. The library stops answering a leaving at the first press inside the panel, so on
 * its own a download folder picked from Add's list would leave the panel up until somebody pressed
 * elsewhere.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';
import {
	LEAVE_MS,
	closesWhenThePointerLeaves,
	inTheGap,
	onThePanel,
	typingIn
} from './popover-leave.svelte';

let panel: HTMLDivElement;
let trigger: HTMLButtonElement;
let elsewhere: HTMLDivElement;
let list: HTMLDivElement;

beforeEach(() => {
	document.body.innerHTML = `
		<button id="door">Add</button>
		<div id="panel"><input id="link" type="url" /><button id="chooser">Download folder</button></div>
		<div id="list" role="listbox"><div role="option" id="option">A folder</div></div>
		<div id="elsewhere">the screen</div>`;
	panel = document.getElementById('panel') as HTMLDivElement;
	trigger = document.getElementById('door') as HTMLButtonElement;
	elsewhere = document.getElementById('elsewhere') as HTMLDivElement;
	list = document.getElementById('list') as HTMLDivElement;
	vi.useFakeTimers();
});

afterEach(() => {
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function move(over: Element, pointerType = 'mouse', at: { x: number; y: number } = { x: 0, y: 0 }) {
	over.dispatchEvent(
		new PointerEvent('pointermove', { bubbles: true, pointerType, clientX: at.x, clientY: at.y })
	);
}

function box(element: Element, left: number, top: number, width: number, height: number) {
	element.getBoundingClientRect = () =>
		({ left, top, right: left + width, bottom: top + height, width, height }) as DOMRect;
}

/** A hover panel, up, watched; returns the close count and the teardown. */
function watched(state: { asked?: boolean; hover?: boolean } = {}) {
	const close = vi.fn();
	const stop = $effect.root(() => {
		closesWhenThePointerLeaves({
			open: () => true,
			hover: () => state.hover ?? true,
			asked: () => state.asked ?? false,
			panel: () => panel,
			trigger: () => trigger,
			close
		});
	});
	flushSync();
	return { close, stop };
}

describe('where the pointer is', () => {
	it('is on the panel over the panel, its control, or a list opened from it', () => {
		expect(onThePanel(panel.querySelector('#chooser'), panel, trigger)).toBe(true);
		expect(onThePanel(trigger, panel, trigger)).toBe(true);
		expect(onThePanel(list.querySelector('#option'), panel, trigger)).toBe(true);
		expect(onThePanel(elsewhere, panel, trigger)).toBe(false);
	});

	it('is on its way in the gap on whichever side the panel opened', () => {
		box(trigger, 100, 100, 40, 30);
		const sides: [number, number, number, number, number, number][] = [
			[0, 138, 320, 200, 120, 134],
			[0, 0, 320, 92, 120, 96],
			[148, 50, 200, 200, 144, 110],
			[0, 50, 92, 200, 96, 110]
		];
		for (const [left, top, width, height, x, y] of sides) {
			box(panel, left, top, width, height);
			expect(inTheGap(x, y, panel, trigger), `panel at ${left},${top}`).toBe(true);
			expect(inTheGap(x + 1000, y + 1000, panel, trigger)).toBe(false);
		}
		box(panel, 90, 90, 100, 100);
		expect(inTheGap(120, 120, panel, trigger), 'overlapping boxes have no gap').toBe(false);
	});

	it('holds the panel while a field in it has the keyboard, and not for a pressed chooser', () => {
		expect(typingIn(panel, panel.querySelector('#link'))).toBe(true);
		expect(typingIn(panel, panel.querySelector('#chooser'))).toBe(false);
		expect(typingIn(panel, elsewhere)).toBe(false);
	});
});

describe('a pointer leaving', () => {
	it('closes the panel after a pick, once the pointer has been away for the delay', () => {
		const { close, stop } = watched();
		/* The pick: the chooser pressed, its list used, the focus back on the chooser. */
		(panel.querySelector('#chooser') as HTMLButtonElement).focus();
		move(list.querySelector('#option')!);
		vi.advanceTimersByTime(LEAVE_MS * 2);
		expect(close).not.toHaveBeenCalled();

		move(elsewhere);
		vi.advanceTimersByTime(LEAVE_MS - 1);
		expect(close).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(close).toHaveBeenCalledOnce();
		stop();
	});

	it('does not close when the pointer comes back within the delay', () => {
		const { close, stop } = watched();
		move(elsewhere);
		move(panel);
		vi.advanceTimersByTime(LEAVE_MS * 3);
		expect(close).not.toHaveBeenCalled();
		stop();
	});

	it('holds while a link is being typed', () => {
		const { close, stop } = watched();
		(panel.querySelector('#link') as HTMLInputElement).focus();
		move(elsewhere);
		vi.advanceTimersByTime(LEAVE_MS * 3);
		expect(close).not.toHaveBeenCalled();
		stop();
	});

	it('leaves a panel somebody pressed the control for, and one not opened by pointing, alone', () => {
		for (const state of [{ asked: true }, { hover: false }]) {
			const { close, stop } = watched(state);
			move(elsewhere);
			vi.advanceTimersByTime(LEAVE_MS * 3);
			expect(close).not.toHaveBeenCalled();
			stop();
		}
	});

	it('gives the pointer about a third of a second to come back', () => {
		const { close, stop } = watched();
		move(elsewhere);
		vi.advanceTimersByTime(250);
		move(panel);
		vi.advanceTimersByTime(LEAVE_MS * 3);
		expect(close).not.toHaveBeenCalled();
		stop();
	});

	it('holds while the pointer crosses the gap to the panel slowly, and not beside it', () => {
		/* A control 40 wide, the panel 8 below it and wider. */
		box(trigger, 100, 0, 40, 30);
		box(panel, 0, 38, 320, 200);
		const { close, stop } = watched();
		for (let step = 0; step < 10; step += 1) {
			move(elsewhere, 'mouse', { x: 120 + step * 5, y: 31 + (step % 7) });
			vi.advanceTimersByTime(100);
		}
		expect(close).not.toHaveBeenCalled();

		move(elsewhere, 'mouse', { x: 400, y: 34 });
		vi.advanceTimersByTime(LEAVE_MS);
		expect(close).toHaveBeenCalledOnce();
		stop();
	});

	it('answers a mouse only', () => {
		const { close, stop } = watched();
		move(elsewhere, 'touch');
		vi.advanceTimersByTime(LEAVE_MS * 3);
		expect(close).not.toHaveBeenCalled();
		stop();
	});
});
