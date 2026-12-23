import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import TagChip from './TagChip.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('opens sharing from the mark of a shared tag, without choosing the tag', () => {
	const onselect = vi.fn();
	const onsharing = vi.fn();
	drawn = mount(TagChip, {
		target: document.body,
		props: { name: 'beach', shared: true, onselect, onsharing }
	}) as Record<string, unknown>;
	flushSync();

	document.querySelector<HTMLButtonElement>('button[aria-label$="Open sharing"]')!.click();

	expect(onsharing).toHaveBeenCalledOnce();
	expect(onselect).not.toHaveBeenCalled();
});

it('draws no mark on a tag nobody was given or refused', () => {
	drawn = mount(TagChip, {
		target: document.body,
		props: { name: 'beach', onsharing: vi.fn() }
	}) as Record<string, unknown>;
	flushSync();

	expect(document.body.textContent).toContain('beach');
	expect(document.querySelector('.mark')).toBeNull();
});
