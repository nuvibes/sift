/* A panel opened from a control: on a phone a sheet from the foot, and under a mouse one that goes
 * when the pointer does. */
import { pressWithMouse } from '../../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import { phoneWidth } from './phone-width.svelte';
import Popover from './Popover.svelte';
import { LEAVE_MS } from './popover-leave.svelte';

const inside = vi.fn();
const onOpenChange = vi.fn();

/** The control, wearing whatever the panel hands it. */
const trigger = createRawSnippet<[{ props: Record<string, unknown> }]>((handed) => ({
	render: () => '<button class="opens">More</button>',
	setup: (node) => {
		const { props } = handed();
		for (const key of Reflect.ownKeys(props)) {
			const value = (props as Record<string | symbol, unknown>)[key];
			if (typeof key === 'symbol') (value as (node: Element) => void)(node);
			else if (typeof value === 'function')
				node.addEventListener(key.slice(2), value as EventListener);
			else if (typeof value === 'string') node.setAttribute(key, value);
		}
	}
}));
const children = createRawSnippet(() => ({
	render: () => '<button class="choice">one</button>',
	setup: (node) => node.addEventListener('click', inside)
}));

interface Given {
	open: boolean;
	label: string;
	hover?: boolean;
	shape?: 'panel' | 'menu';
	onOpenChange: (open: boolean) => void;
	trigger: typeof trigger;
	children: typeof children;
}

let drawn: Record<string, unknown> | null = null;
let props: Given;

beforeEach(() => {
	vi.useFakeTimers();
	inside.mockReset();
	onOpenChange.mockReset();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function show(more: Partial<Given> = {}): void {
	props = reactiveProps<Given>({
		open: false,
		label: 'Add media',
		onOpenChange,
		trigger,
		children,
		...more
	});
	drawn = mount(Popover, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

async function pass(ms: number): Promise<void> {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

const opens = () => document.querySelector<HTMLElement>('.opens')!;
const panel = () => document.querySelector<HTMLElement>('[role="dialog"]');
const choice = () => document.querySelector<HTMLElement>('.choice')!;

function mouse(type: string, on: Element): void {
	on.dispatchEvent(
		new PointerEvent(type, { bubbles: type === 'pointermove', pointerType: 'mouse' })
	);
	flushSync();
}

describe('on a phone', () => {
	beforeEach(() => {
		phoneWidth.yes = true;
	});

	it('opens as a sheet headed with its name, holding what the panel holds', async () => {
		show();
		expect(panel()).toBeNull();
		pressWithMouse(opens());
		await pass(0);
		expect(panel()?.classList.contains('menu-sheet')).toBe(true);
		expect(panel()?.getAttribute('aria-label')).toBe('Add media');
		expect(words(panel()?.querySelector('.menu-sheet-head'))).toBe('Add media');
		expect(panel()?.querySelector('.sheet-body .choice')).not.toBeNull();
	});

	it.each<['panel' | 'menu', boolean]>([
		['panel', false],
		['menu', true]
	])('lays a %s out as rows only where it is one', (shape, rows) => {
		show({ open: true, shape });
		expect(panel()?.querySelector('.sheet-body')?.classList.contains('rows')).toBe(rows);
	});

	it('does not press what it puts under the finger with the tap that opened it', () => {
		show({ open: true });
		const landing = () =>
			choice().dispatchEvent(
				new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })
			);
		landing();
		expect(inside).not.toHaveBeenCalled();

		choice().dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
		landing();
		expect(inside).toHaveBeenCalledOnce();
	});

	it.each([
		[
			'its Close',
			() => panel()!.querySelector<HTMLButtonElement>('button[aria-label="Close"]')!.click()
		],
		['Back', () => void pressBack()]
	])('is put away by %s, and tells its caller', (_name, goes) => {
		hasCloseWatcher();
		show({ open: true });
		goes();
		flushSync();
		expect(props.open).toBe(false);
		expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
	});

	it('is put away by pulling its head down', () => {
		show({ open: true });
		const head = panel()!.querySelector('.menu-sheet-head')!;
		const finger = { bubbles: true, pointerType: 'touch', isPrimary: true, pointerId: 1 };
		head.dispatchEvent(new PointerEvent('pointerdown', { ...finger, clientY: 300 }));
		head.dispatchEvent(new PointerEvent('pointerup', { ...finger, clientY: 500 }));
		flushSync();
		expect(props.open).toBe(false);
	});
});

describe('under a mouse', () => {
	it('opens under the pointer and goes once the pointer has been away for long enough', async () => {
		show({ hover: true });
		mouse('pointerenter', opens());
		await pass(0);
		expect(panel()?.classList.contains('popover-panel')).toBe(true);
		onOpenChange.mockReset();

		mouse('pointermove', choice());
		await pass(LEAVE_MS * 2);
		expect(props.open, 'it went from under the pointer').toBe(true);

		mouse('pointermove', document.body);
		await pass(LEAVE_MS - 1);
		expect(props.open).toBe(true);
		await pass(1);
		expect(props.open).toBe(false);
		expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
	});

	it('is held by the pointer coming back to its control', async () => {
		show({ hover: true });
		mouse('pointerenter', opens());
		await pass(0);
		mouse('pointermove', document.body);
		await pass(LEAVE_MS - 50);
		mouse('pointermove', opens());
		await pass(LEAVE_MS * 2);
		expect(props.open).toBe(true);
	});

	it('stays when its control was pressed, wherever the pointer goes', async () => {
		show({ hover: true });
		mouse('pointerenter', opens());
		await pass(0);
		pressWithMouse(opens());
		await pass(0);
		mouse('pointermove', document.body);
		await pass(LEAVE_MS * 3);
		expect(props.open).toBe(true);
	});
});
