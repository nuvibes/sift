/* The folders a file can be moved to, two of one name told apart by where they are. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../test-setup';
import MoveDialog from './MoveDialog.svelte';

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('offers each folder by name, and sends the one chosen', async () => {
	const onconfirm = vi.fn();
	const folders = [
		{ id: 'f1', name: 'beach', path: 'pictures/beach' },
		{ id: 'f2', name: 'beach', path: 'clips/beach' },
		{ id: 'f3', name: 'dunes' }
	];
	drawn = mount(MoveDialog, {
		target: document.body,
		props: { open: true, count: 2, folders, onconfirm }
	}) as Record<string, unknown>;
	flushSync();

	pressWithMouse(document.querySelector('[role="alertdialog"] [aria-haspopup="listbox"]')!);
	flushSync();
	const items = [...document.querySelectorAll('.ui-select-item')];
	const said = items.map(words);
	expect(said[0]).toMatch(/^beach.*pictures/);
	expect(said[1]).toMatch(/^beach.*clips/);
	expect(said[2]).toBe('dunes');

	pressWithMouse(items[1]);
	await tick();
	flushSync();
	document.querySelector<HTMLButtonElement>('.confirm')!.click();

	expect(onconfirm.mock.calls).toEqual([['f2', null]]);
});
