import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import ContextMenu from './ContextMenu.svelte';
import Fold from './Fold.svelte';
import { theMenu } from './menu-portal';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

/** What the row's Close would do. */
let closes: () => void;

/** A row that notes where it was told to draw its flyout. */
function row(told: (where: Element | null | undefined) => void) {
	return createRawSnippet(() => ({
		render: () => '<p class="row">a row</p>',
		setup: () => {
			const menu = theMenu();
			told(menu.where());
			closes = menu.close;
		}
	}));
}

it('sends a flyout to the end of the document from a row in no menu', () => {
	const told = vi.fn();
	drawn = mount(Fold, {
		target: document.body,
		props: { summary: 'more', children: row(told) }
	}) as Record<string, unknown>;
	flushSync();

	expect(told).toHaveBeenCalledExactlyOnceWith(null);
	expect(closes, 'there is no menu to close').not.toThrow();
	flushSync();
	expect(document.querySelector('.row')).not.toBeNull();
});

it('sends it where the menu around the row is drawn', async () => {
	const told = vi.fn();
	const box = document.body.appendChild(document.createElement('div'));
	drawn = mount(ContextMenu, {
		target: document.body,
		props: {
			portalTo: box,
			children: createRawSnippet(() => ({ render: () => '<div class="file">a file</div>' })),
			items: row(told)
		}
	}) as Record<string, unknown>;
	flushSync();

	document
		.querySelector('.file')!
		.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
	await vi.waitFor(() => {
		flushSync();
		expect(box.querySelector('.row')).not.toBeNull();
	});

	expect(told).toHaveBeenLastCalledWith(box);
});
