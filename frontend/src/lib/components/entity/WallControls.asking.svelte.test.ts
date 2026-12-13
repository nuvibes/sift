/* When a wall's own box asks the wall to search: once typing pauses, never for a bare word of one
 * or two letters, and immediately on Enter at any length. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import WallControls from './WallControls.svelte';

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
	host?.remove();
	vi.useRealTimers();
});

function draw(onsettled: (typed: string) => void): HTMLInputElement {
	drawn = mount(WallControls, {
		target: host,
		props: { noun: 'site', plural: 'sites', term: '', onsettled }
	}) as Record<string, unknown>;
	flushSync();
	return host.querySelector('input') as HTMLInputElement;
}

function type(box: HTMLInputElement, text: string): void {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

it('asks once typing pauses, from the third letter', async () => {
	const onsettled = vi.fn();
	const box = draw(onsettled);
	for (const text of ['b', 'be', 'bea', 'beac', 'beach']) {
		type(box, text);
		await vi.advanceTimersByTimeAsync(400);
	}
	expect(onsettled.mock.calls.map(([words]) => words)).toEqual(['bea', 'beac', 'beach']);
});

it('asks nothing for a bare word of one or two letters until Enter', async () => {
	const onsettled = vi.fn();
	const box = draw(onsettled);
	type(box, 'be');
	await vi.advanceTimersByTimeAsync(1000);
	expect(onsettled).not.toHaveBeenCalled();
	box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
	flushSync();
	expect(onsettled.mock.calls).toEqual([['be']]);
});

it('still asks when the box is emptied, so the wall stops searching', async () => {
	const onsettled = vi.fn();
	const box = draw(onsettled);
	type(box, 'beach');
	await vi.advanceTimersByTimeAsync(400);
	type(box, 'b');
	await vi.advanceTimersByTimeAsync(400);
	type(box, '');
	await vi.advanceTimersByTimeAsync(400);
	expect(onsettled.mock.calls.map(([words]) => words)).toEqual(['beach', '']);
});
