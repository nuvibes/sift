/* One question asked once for a whole group: a menu, a switch or a fixed answer at its head. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import PresetGroup from './PresetGroup.svelte';
import { drilldown } from './drilldown.svelte';

type Props = ComponentProps<typeof PresetGroup>;

const OPTIONS = [
	{ value: 'skip', label: 'Leave alone' },
	{ value: 'merge', label: 'Fill in' }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	Element.prototype.setPointerCapture = vi.fn();
	Element.prototype.releasePointerCapture = vi.fn();
	Element.prototype.hasPointerCapture = vi.fn(() => false);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	drilldown.close();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

function props(over: Partial<Props>): Props {
	return {
		heading: 'Fields',
		label: 'For every field',
		pageTitle: 'Fields',
		editLabel: 'Choose for each field',
		children: createRawSnippet(() => ({ render: () => '<p>rows</p>' })),
		...over
	};
}

async function draw(over: Partial<Props>): Promise<void> {
	drawn = mount(PresetGroup, { target: host, props: props(over) });
	await settle();
}

const control = () => host.querySelector<HTMLButtonElement>('[role="switch"]');
const menu = () => host.querySelector<HTMLElement>('.ui-select');

async function open(): Promise<HTMLElement[]> {
	pressWithMouse(menu()!);
	await settle();
	return [...document.body.querySelectorAll<HTMLElement>('.ui-select-item')];
}

const named = (items: HTMLElement[], label: string) =>
	items.find((one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label);

it('says a fixed answer in words, with nothing to press but the way in', async () => {
	await draw({ fixed: 'Always on' });
	expect(host.textContent).toContain('Always on');
	expect(control()).toBeNull();
	expect(menu()).toBeNull();
	expect([...host.querySelectorAll('button')]).toHaveLength(1);
});

it('sends the whole group on or off from a switch at its head', async () => {
	const onswitch = vi.fn();
	await draw({ on: false, onswitch });
	expect(control()?.getAttribute('aria-checked')).toBe('false');
	control()?.click();
	await settle();
	expect(onswitch).toHaveBeenCalledExactlyOnceWith(true);
});

it('cannot be switched until the answer the group holds is known', async () => {
	const onswitch = vi.fn();
	await draw({ on: null, onswitch });
	expect(control()?.getAttribute('aria-checked')).toBe('false');
	expect(control()?.disabled || control()?.getAttribute('aria-disabled') === 'true').toBe(true);
	control()?.click();
	await settle();
	expect(onswitch).not.toHaveBeenCalled();
});

it('reads Custom while the group disagrees, and choosing that reading changes nothing', async () => {
	const onchoose = vi.fn();
	await draw({ options: OPTIONS, shared: null, onchoose });
	expect(menu()?.textContent).toContain('Custom');

	pressWithMouse(named(await open(), 'Custom')!);
	await settle();
	expect(onchoose).not.toHaveBeenCalled();

	pressWithMouse(named(await open(), 'Leave alone')!);
	await settle();
	expect(onchoose).toHaveBeenCalledExactlyOnceWith('skip');
});

it('offers no Custom once the group agrees', async () => {
	await draw({ options: OPTIONS, shared: 'merge' });
	expect(menu()?.textContent).toContain('Fill in');
	const items = await open();
	expect(named(items, 'Leave alone')).toBeDefined();
	expect(named(items, 'Custom')).toBeUndefined();
});

it.each([
	['none', {}, 0],
	['two', { fixed: 'Always on', on: true }, 2]
])('refuses to be drawn with %s of its three kinds of answer', (_many, over, count) => {
	expect(() => {
		drawn = mount(PresetGroup, { target: host, props: props(over) });
		flushSync();
	}).toThrow(`the "Fields" group needs exactly one of options, on or fixed, and it has ${count}`);
});
