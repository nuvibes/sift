/* What the shuffle press on a bar says of itself where the pointer rests. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { sentenceOf } from '$lib/tips/hints';
import Transport from './Transport.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const rest = (on: Element) =>
	on.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
const tip = () => words(document.querySelector('[role="tooltip"]'));

async function said(why?: string) {
	drawn = mount(Transport, {
		target: document.body,
		props: { playing: false, shuffle: { on: false, onpress: vi.fn(), why } }
	}) as Record<string, unknown>;
	flushSync();
	rest([...document.querySelectorAll('button')].at(-1)!);
	await vi.waitFor(() => {
		flushSync();
		expect(tip()).not.toBe('');
	});
	return tip();
}

it('names shuffle and its key', async () => {
	expect(await said()).toBe('ShuffleS');
});

it('gives the reason in place of the key where it cannot act', async () => {
	expect(await said('only one file')).toBe(`Shuffle${sentenceOf('only one file')}`);
});
