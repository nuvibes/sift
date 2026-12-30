/* What a feature runs on: choosing a GPU waits for the model runtime, and the row says so. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { pressWithMouse } from '../../test-setup';
import DeviceRow from './DeviceRow.svelte';
import type { SettingEntry } from './settings';
import faces from './Faces.svelte?raw';
import semantic from './Semantic.svelte?raw';
import watermarks from './Watermarks.svelte?raw';

const SAID = 'Sift is still checking whether the models run on the GPU or the CPU.';

const ENTRY = {
	key: 'faces.device',
	label: 'Run recognition on',
	value: 'auto',
	default: 'auto',
	choices: ['auto', 'cpu', 'nvidia'],
	choice_labels: ['Automatic', 'CPU', 'NVIDIA GPU'],
	scope: 'app'
} as unknown as SettingEntry;

/* jsdom has no pointer capture, which the menu asks about on a press. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, configurable: true });
	}
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

async function choose(label: string) {
	pressWithMouse(host.querySelector<HTMLElement>('.ui-select')!);
	await vi.advanceTimersByTimeAsync(20);
	const item = [...document.querySelectorAll<HTMLElement>('.ui-select-item')].find(
		(one) => one.querySelector('.ui-select-item-label')?.textContent?.trim() === label
	);
	expect(item, `no choice labelled ${label}`).toBeTruthy();
	pressWithMouse(item!);
	await vi.advanceTimersByTimeAsync(1000);
	flushSync();
}

const said = () => host.querySelector('[role="status"]')?.textContent ?? '';

it('says it is checking for as long as a GPU chosen here is waited for', async () => {
	let answer!: () => void;
	const onchange = vi.fn(() => new Promise<void>((done) => (answer = done)));
	drawn = mount(DeviceRow, { target: host, props: { entry: ENTRY, value: 'auto', onchange } });
	flushSync();
	expect(said()).toBe('');

	await choose('NVIDIA GPU');
	expect(onchange).toHaveBeenCalledWith('nvidia');
	expect(said()).toBe(SAID);

	answer();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
	expect(said()).toBe('');
});

it('says nothing over the CPU, which asks the runtime nothing', async () => {
	const onchange = vi.fn(() => new Promise<void>(() => {}));
	drawn = mount(DeviceRow, { target: host, props: { entry: ENTRY, value: 'auto', onchange } });
	flushSync();
	await choose('CPU');
	expect(onchange).toHaveBeenCalledWith('cpu');
	expect(said()).toBe('');
});

it.each([
	['Faces', faces],
	['Smart Search', semantic],
	['Watermarks', watermarks]
])('is the device row of %s, handed a save it can wait for', (_pane, source) => {
	expect(source).toMatch(/<DeviceRow[^>]*onchange=\{\(next\) => save\(key, next\)\}/);
});
