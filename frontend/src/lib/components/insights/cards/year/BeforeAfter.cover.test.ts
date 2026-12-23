/* Two months side by side, each part of a bar with its time where the pointer rests. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import BeforeAfter from './BeforeAfter.svelte';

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

it('says the time of the part it rests on', async () => {
	const bar = (label: string, video: string, image: string) => ({
		label,
		parts: [
			{ kind: 'video', value: Number(video), said: `${video} hours` },
			{ kind: 'image', value: Number(image), said: `${image} hours` }
		]
	});
	drawn = mount(BeforeAfter, {
		target: document.body,
		props: { chart: { unit: 'ms', bars: [bar('Jan', '6', '2'), bar('Dec', '1', '9')] } as never }
	}) as Record<string, unknown>;
	flushSync();
	expect([...document.querySelectorAll('.lead')].map(words)).toEqual(['Videos', 'Pictures']);

	rest(document.querySelector('[aria-label="Dec"] [aria-label="Pictures: 9 hours"] .hit')!);

	await vi.waitFor(() => {
		flushSync();
		expect(tip()).toBe('Pictures9 hours');
	});
});
