/* Parts of a whole, each with its share on it and its figure where the pointer rests. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import Shares from './Shares.svelte';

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

it('says the figure of the part it rests on, and draws no part of nothing', async () => {
	drawn = mount(Shares, {
		target: document.body,
		props: {
			parts: [
				{ kind: 'video', value: 3 },
				{ kind: 'gif', value: 0 },
				{ kind: 'image', value: 1 }
			],
			format: (value: number) => `${value} views`
		}
	}) as Record<string, unknown>;
	flushSync();
	expect([...document.querySelectorAll('li')].map(words)).toEqual(['Videos 75%', 'Pictures 25%']);

	rest(document.querySelectorAll('.block')[1]);

	await vi.waitFor(() => {
		flushSync();
		expect(tip()).toBe('Pictures1 views');
	});
});
