import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import Tree from './Tree.svelte';
import { Selection } from './selection.svelte';
import { TileGesture, TILE_ID } from './tile-gesture.svelte';
import type { TreeNode } from './tree';

/* Picking several folders in a tree that is one part of a longer list (`Settings > Folders`): the
 * walls' rules, from the screen's own gesture, with the selected state said to a screen reader. */

const menuRows = createRawSnippet<[string, string]>((id) => ({
	render: () => `<div role="menuitem" data-id="${id()}">Share</div>`
}));

const nodes: TreeNode[] = [
	{ id: 'a', label: 'Alpha' },
	{ id: 'b', label: 'Beta' },
	{ id: 'c', label: 'Gamma' },
	{ id: 'd', label: 'Delta' }
];

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
});

function render() {
	host = document.createElement('div');
	document.body.append(host);
	const selection = new Selection();
	const order = () =>
		[...host.querySelectorAll(`[${TILE_ID}]`)].map((row) => row.getAttribute(TILE_ID) ?? '');
	const gesture = new TileGesture(selection, order);
	const props = reactiveProps({ nodes, label: 'Folders', selection, gesture, rowMenu: menuRows });
	mounted = mount(Tree, { target: host, props });
	flushSync();
	const row = (id: string) => host.querySelector(`#tree-${id}`) as HTMLElement;
	const click = (id: string, init: MouseEventInit = {}) => {
		row(id).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ...init }));
		flushSync();
	};
	const key = (id: string, init: KeyboardEventInit) => {
		row(id).focus();
		row(id).dispatchEvent(
			new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
		);
		flushSync();
	};
	return { selection, row, click, key };
}

describe('picking folders in the tree', () => {
	it('Ctrl+click picks, and says so to a screen reader', () => {
		const { selection, row, click } = render();
		click('b', { ctrlKey: true });
		expect([...selection.ids]).toEqual(['b']);
		expect(row('b').getAttribute('aria-selected')).toBe('true');
		expect(row('a').getAttribute('aria-selected')).toBe('false');
		expect(host.querySelector('[role="tree"]')?.getAttribute('aria-multiselectable')).toBe('true');
	});

	it('a plain click with nothing picked picks nothing, as before', () => {
		const { selection, click } = render();
		click('b');
		expect(selection.count).toBe(0);
	});

	it('Shift takes the run over the rows on screen', () => {
		const { selection, click } = render();
		click('a', { ctrlKey: true });
		click('c', { shiftKey: true });
		expect([...selection.ids].sort()).toEqual(['a', 'b', 'c']);
	});

	it('the keyboard picks: Ctrl+Space, then Space alone once something is picked', () => {
		const { selection, key } = render();
		key('a', { key: ' ', ctrlKey: true });
		expect([...selection.ids]).toEqual(['a']);
		key('d', { key: ' ' });
		expect([...selection.ids].sort()).toEqual(['a', 'd']);
	});

	it("a picked row's menu is named for everything picked; another row's for itself", () => {
		const { click } = render();
		click('a', { ctrlKey: true });
		click('b', { ctrlKey: true });
		const named = (id: string) =>
			host.querySelector(`#tree-${id} button.more`)?.getAttribute('aria-label');
		expect(named('a')).toBe('Actions for 2 folders');
		expect(named('c')).toBe('Actions for Gamma');
	});
});
