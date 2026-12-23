/* Whether closing the window keeps Sift running: what the shell answers is what is shown. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ can: vi.fn(), read: vi.fn(), set: vi.fn() }));

vi.mock('$lib/bridge', async (importOriginal) => {
	const actual = await importOriginal<typeof import('$lib/bridge')>();
	return {
		...actual,
		bridge: {
			...actual.bridge,
			canKeepRunningWhenClosed: mocks.can,
			keepRunningWhenClosed: mocks.read,
			setKeepRunningWhenClosed: mocks.set
		}
	};
});

import ClosingTheWindow from './ClosingTheWindow.svelte';
import { KEEP_RUNNING } from './ClosingTheWindow.search';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host.remove();
	vi.resetAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw(): Promise<void> {
	drawn = mount(ClosingTheWindow, { target: host });
	await settle();
}

const control = () =>
	host.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="${KEEP_RUNNING.name}"]`);
const checked = () => control()?.getAttribute('aria-checked');

it('draws the switch the way the shell has it, once the shell has answered', async () => {
	let answer: (on: boolean) => void = () => {};
	mocks.can.mockReturnValue(true);
	mocks.read.mockReturnValue(new Promise((resolve) => (answer = resolve)));
	await draw();
	expect(host.textContent?.trim()).toBe('');

	answer(true);
	await settle();
	expect(host.textContent).toContain('Closing the window');
	expect(checked()).toBe('true');
});

it('draws nothing where the shell cannot keep it running, and does not ask', async () => {
	mocks.can.mockReturnValue(false);
	await draw();
	expect(host.textContent?.trim()).toBe('');
	expect(mocks.read).not.toHaveBeenCalled();
});

it('draws nothing where the shell has no true answer', async () => {
	mocks.can.mockReturnValue(true);
	mocks.read.mockResolvedValue(null);
	await draw();
	expect(control()).toBeNull();
	expect(host.textContent?.trim()).toBe('');
});

it('moves at once when pressed, then shows what the shell kept', async () => {
	let kept: (on: boolean) => void = () => {};
	mocks.can.mockReturnValue(true);
	mocks.read.mockResolvedValue(false);
	mocks.set.mockReturnValue(new Promise((resolve) => (kept = resolve)));
	await draw();

	control()?.click();
	await settle();
	expect(mocks.set).toHaveBeenCalledExactlyOnceWith(true);
	expect(checked()).toBe('true');

	kept(false);
	await settle();
	expect(checked()).toBe('false');
});
