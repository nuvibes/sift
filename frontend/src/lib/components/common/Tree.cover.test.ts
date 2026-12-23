// SPDX-License-Identifier: AGPL-3.0-or-later
/* Picking folders in a tree that stands alone, a hold that picks on a screen that sweeps, and the
   arrows that step out of a folder as well as into it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { Selection } from './selection.svelte';
import { PRESS_HOLD_MS, TileGesture } from './tile-gesture.svelte';
import type { TreeNode } from './tree';
import Tree from './Tree.svelte';

const NODES: TreeNode[] = [
	{
		id: 'clips',
		label: 'Clips',
		children: [
			{ id: 'dunes', label: 'Dunes' },
			{ id: 'marsh', label: 'Marsh' }
		]
	},
	{ id: 'stills', label: 'Stills' }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
const onselect = vi.fn();

function draw(more: Partial<ComponentProps<typeof Tree>> = {}): void {
	drawn = mount(Tree, {
		target: host,
		props: { nodes: NODES, label: 'Folders', onselect, ...more }
	}) as Record<string, unknown>;
	flushSync();
}

const row = (id: string) => host.querySelector<HTMLElement>(`#tree-${id}`)!;
const ids = () => [...host.querySelectorAll('[role="treeitem"]')].map((one) => one.id.slice(5));
const picked = () =>
	[...host.querySelectorAll('[aria-selected="true"]')].map((one) => one.id.slice(5));
const at = () => document.activeElement?.id.slice(5);

function click(id: string, init: MouseEventInit = {}): MouseEvent {
	const event = new MouseEvent('click', { bubbles: true, cancelable: true, ...init });
	row(id).dispatchEvent(event);
	flushSync();
	return event;
}

function key(name: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
	(document.activeElement ?? row('clips')).dispatchEvent(event);
	flushSync();
	return event;
}

beforeEach(() => {
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(async () => {
	vi.useRealTimers();
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	onselect.mockReset();
});

describe('picking in a tree on its own', () => {
	it('opens on a plain press while nothing is picked', () => {
		draw({ selection: new Selection() });
		click('clips');
		expect(ids()).toEqual(['clips', 'dunes', 'marsh', 'stills']);
		expect(picked()).toEqual([]);
		expect(onselect).toHaveBeenCalledExactlyOnceWith('clips');
	});

	it('picks with a modifier and then with a plain press, opening nothing', () => {
		draw({ selection: new Selection() });
		const beyond = vi.fn();
		document.body.addEventListener('click', beyond);
		expect(click('stills', { metaKey: true }).defaultPrevented).toBe(true);
		expect(picked()).toEqual(['stills']);
		click('clips');
		expect(picked()).toEqual(['clips', 'stills']);
		click('stills');
		expect(picked()).toEqual(['clips']);
		expect(ids(), 'a press that picked also opened the folder').toEqual(['clips', 'stills']);
		expect(onselect).not.toHaveBeenCalled();
		expect(beyond, 'a press that picked reached what the tree stands in').not.toHaveBeenCalled();
		document.body.removeEventListener('click', beyond);
		expect(row('stills').tabIndex, 'the keyboard is left somewhere else').toBe(0);
	});

	it('takes a run over the rows on screen, those inside an open folder with them', () => {
		draw({ selection: new Selection() });
		click('clips');
		click('clips', { ctrlKey: true });
		click('stills', { shiftKey: true });
		expect(picked()).toEqual(['clips', 'dunes', 'marsh', 'stills']);
	});
});

describe('a hold on a screen with its own press rules', () => {
	function hold(ending?: 'pointerup' | 'pointerleave' | 'pointercancel'): void {
		vi.useFakeTimers();
		const selection = new Selection();
		draw({ selection, gesture: new TileGesture(selection, ids) });
		row('stills').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		if (ending) row('stills').dispatchEvent(new PointerEvent(ending, { bubbles: true }));
		vi.advanceTimersByTime(PRESS_HOLD_MS);
		window.dispatchEvent(new PointerEvent('pointerup'));
		flushSync();
	}

	it('picks the folder held', () => {
		hold();
		expect(picked()).toEqual(['stills']);
	});

	for (const ending of ['pointerup', 'pointerleave', 'pointercancel'] as const) {
		it(`picks nothing when the hold is cut short by ${ending}`, () => {
			hold(ending);
			expect(picked()).toEqual([]);
		});
	}
});

describe('the arrows', () => {
	beforeEach(() => {
		draw();
		row('clips').focus();
		flushSync();
	});

	it('step into an open folder and back out to it, then shut it', () => {
		key('ArrowRight');
		expect(at()).toBe('clips');
		key('ArrowRight');
		expect(at()).toBe('dunes');
		key('ArrowDown');
		expect(at()).toBe('marsh');
		key('ArrowLeft');
		expect(at()).toBe('clips');
		key('ArrowLeft');
		expect(ids()).toEqual(['clips', 'stills']);
	});

	it('step back up a row, and stay on the first one', () => {
		key('ArrowDown');
		expect(at()).toBe('stills');
		key('ArrowUp');
		expect(at()).toBe('clips');
		expect(key('ArrowUp').defaultPrevented).toBe(true);
		expect(at()).toBe('clips');
	});

	it('leave every other key to the page', () => {
		expect(key('a').defaultPrevented).toBe(false);
		expect(at()).toBe('clips');
		expect(onselect).not.toHaveBeenCalled();
	});
});
