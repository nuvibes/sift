import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import type { Verb } from './verbs';
import VerbMore from './VerbMore.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('draws only the door, over everything picked, when nothing is left for the dots', async () => {
	const run = vi.fn();
	const door: Verb = {
		id: 'add',
		label: 'Add to',
		icon: 'add',
		children: [{ id: 'tag', label: 'Tag', icon: 'shoppingmode', run }]
	};
	drawn = mount(VerbMore, {
		target: document.body,
		props: { verbs: [], ids: ['f1', 'f2'], noun: 'file', door }
	}) as Record<string, unknown>;
	flushSync();
	const presses = [...document.querySelectorAll('button')];
	expect(presses).toHaveLength(1);
	expect(words(presses[0])).toContain('Add to');

	presses[0].dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	const row = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>('[role="menu"] [role="menuitem"]');
		expect(found).not.toBeNull();
		return found!;
	});
	row.click();
	flushSync();

	expect(run).toHaveBeenCalledOnce();
	expect(run.mock.calls[0][0]).toEqual(['f1', 'f2']);
});
