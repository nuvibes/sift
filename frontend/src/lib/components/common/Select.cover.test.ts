import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import Select, { type SelectOption } from './Select.svelte';
import { phoneWidth } from './phone-width.svelte';
import { reactiveProps, words } from '$lib/design/testing.svelte';

const OPTIONS: SelectOption[] = [
	{ value: 'name', label: 'Name' },
	{ value: 'size', label: 'Size' },
	{ value: 'age', label: 'Age' }
];

interface Given {
	options: SelectOption[];
	value?: string;
	id?: string;
	label?: string;
	open?: boolean;
	fromTheBar?: boolean;
	onValueChange?: (value: string) => void;
	onListPointer?: (inside: boolean) => void;
	onOpenChange?: (open: boolean) => void;
}

let drawn: Record<string, unknown> | null = null;
let props: Given;

beforeEach(() => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, {
				value: () => false,
				writable: true,
				configurable: true
			});
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

function show(given: Partial<Given> = {}): void {
	props = reactiveProps<Given>({ options: OPTIONS, value: 'name', open: false, ...given });
	drawn = mount(Select, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

function press(): void {
	pressWithMouse(document.querySelector<HTMLElement>('.ui-select'));
	flushSync();
}

function row(label: string): HTMLElement {
	const found = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label
	);
	if (!found) throw new Error(`no row called ${label}`);
	return found;
}

const list = () => document.querySelector<HTMLElement>('.ui-select-content');
const head = () => document.querySelector<HTMLElement>('.menu-sheet-head');

describe('the focus once the list is closed', () => {
	const trigger = () => document.querySelector<HTMLElement>('.ui-select')!;

	it('goes back to the control when Escape closed a list the mouse had opened', () => {
		show({ label: 'Order' });
		trigger().focus();
		press();
		expect(props.open).toBe(true);
		trigger().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();

		expect(props.open).toBe(false);
		expect(document.activeElement).toBe(trigger());
	});

	it('leaves the control when the mouse did both, so that no ring stays on it', () => {
		show({ label: 'Order' });
		trigger().focus();
		press();
		pressWithMouse(row('Size'));
		flushSync();

		expect(props.open).toBe(false);
		expect(document.activeElement).not.toBe(trigger());
	});
});

describe('on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});

	it('opens as a sheet headed with its own name', () => {
		show({ label: 'Order' });
		press();
		expect(list()?.classList.contains('menu-sheet')).toBe(true);
		expect(words(head())).toBe('Order');
	});

	it('is headed with the words of the field it sits in when it has no name', () => {
		const label = document.createElement('label');
		label.htmlFor = 'chooser';
		label.textContent = ' Sort by ';
		document.body.append(label);
		show({ id: 'chooser' });
		press();
		expect(words(head())).toBe('Sort by');
	});

	it('is headed with nothing when nobody names it', () => {
		show();
		press();
		expect(words(head())).toBe('');
	});

	it('leaves the keyboard down over a long list, and takes the caret on a wide window', () => {
		const many = Array.from({ length: 12 }, (_, at) => ({ value: `v${at}`, label: `Row ${at}` }));
		const box = () => list()!.querySelector('input');
		show({ label: 'Order', options: many, open: true });
		expect(box()).not.toBeNull();
		expect(document.activeElement).not.toBe(box());

		unmount(drawn!, { outro: false });
		document.body.innerHTML = '';
		phoneWidth.yes = false;
		show({ label: 'Order', options: many, open: true });
		expect(document.activeElement).toBe(box());
	});

	it('chooses the row pressed and closes', () => {
		const onValueChange = vi.fn();
		show({ label: 'Order', onValueChange });
		press();
		pressWithMouse(row('Size'));
		flushSync();

		expect(onValueChange).toHaveBeenCalledExactlyOnceWith('size');
		expect(props.value).toBe('size');
		expect(props.open).toBe(false);
	});

	it('does not choose a row with the end of the tap that opened it', () => {
		const onValueChange = vi.fn();
		show({ label: 'Order', open: true, onValueChange });
		row('Size').dispatchEvent(
			new PointerEvent('pointerup', { bubbles: true, cancelable: true, pointerType: 'touch' })
		);
		row('Size').dispatchEvent(
			new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })
		);
		flushSync();

		expect(onValueChange).not.toHaveBeenCalled();
		expect(props.open).toBe(true);
	});

	it.each([
		[
			'its Close',
			() => head()!.querySelector<HTMLButtonElement>('button[aria-label="Close"]')!.click()
		],
		['Back', () => void pressBack()]
	])('is put away by %s, and tells its caller', (_name, goes) => {
		hasCloseWatcher();
		const onOpenChange = vi.fn();
		show({ label: 'Order', open: true, onOpenChange });
		goes();
		flushSync();
		expect(props.open).toBe(false);
		expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
	});

	it('is put away by pulling its head down', () => {
		show({ label: 'Order', open: true });
		const finger = { bubbles: true, pointerType: 'touch', isPrimary: true, pointerId: 1 };
		head()?.dispatchEvent(
			new PointerEvent('pointerdown', { ...finger, clientX: 100, clientY: 300 })
		);
		head()?.dispatchEvent(new PointerEvent('pointerup', { ...finger, clientX: 100, clientY: 500 }));
		flushSync();
		expect(props.open).toBe(false);
	});
});

describe('a pointer over the open list', () => {
	it.each([
		['hung from the bar', true],
		['anywhere else', false]
	])('is told to the caller as it comes and goes, %s', (_, fromTheBar) => {
		const onListPointer = vi.fn();
		show({ label: 'Order', open: true, fromTheBar, onListPointer });
		expect(list()?.classList.contains('from-bar')).toBe(fromTheBar);

		list()?.dispatchEvent(new MouseEvent('mouseenter'));
		expect(onListPointer).toHaveBeenLastCalledWith(true);
		list()?.dispatchEvent(new MouseEvent('mouseleave'));
		expect(onListPointer).toHaveBeenLastCalledWith(false);
		expect(onListPointer).toHaveBeenCalledTimes(2);
	});
});

describe('typing into a long list', () => {
	it('says so when nothing matches, and brings the rows back when the words go', () => {
		const options = Array.from({ length: 12 }, (_, at) => ({
			value: `v${at}`,
			label: `shelf ${at}`
		}));
		show({ label: 'Shelf', options, value: 'v0', open: true });
		const box = document.querySelector<HTMLInputElement>('.ui-select-filter input');
		if (!box) throw new Error('no filter box');
		const type = (words: string) => {
			box.value = words;
			box.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		};

		type('marram');
		expect(document.querySelectorAll('.ui-select-item')).toHaveLength(0);
		expect(document.querySelector('.ui-select-none')?.textContent).toBe('No matches');

		type('');
		expect(document.querySelector('.ui-select-none')).toBeNull();
		expect(document.querySelectorAll('.ui-select-item')).toHaveLength(12);
	});
});
