import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import DataRow from './DataRow.svelte';
import { COLUMNS, type Declared } from './DataRows.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

const IDS = ['f1', 'f2'];
const DECLARED: Declared = { columns: [{ id: 'name', width: '1fr' }], actions: '8rem' };

/** A row in declared columns, with one verb over the things it stands for. */
function draw(run: (ids: string[]) => void): HTMLElement {
	const host = document.body.appendChild(document.createElement('ul'));
	drawn = mount(DataRow, {
		target: host,
		props: {
			cells: { name: createRawSnippet(() => ({ render: () => '<span>clips</span>' })) },
			verbs: [{ id: 'share', label: 'Share', icon: 'group', run }],
			ids: IDS,
			menuLabel: 'More for clips',
			menuHeading: '2 files'
		},
		context: new Map<unknown, unknown>([[COLUMNS, DECLARED]])
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

async function pressShare(): Promise<void> {
	const menu = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>('[role="menu"]');
		expect(found).not.toBeNull();
		return found!;
	});
	expect(words(menu)).toContain('2 files');
	const row = [...menu.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === 'Share'
	)!;
	row.click();
	flushSync();
}

describe("a row's verbs in declared columns", () => {
	it('act on everything the row stands for from the three dots', async () => {
		const run = vi.fn();
		draw(run)
			.querySelector('button[aria-label="More for clips"]')!
			.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		await pressShare();

		expect(run).toHaveBeenCalledOnce();
		expect(run.mock.calls[0][0]).toEqual(IDS);
	});

	it('act on the same things from a right-click', async () => {
		const run = vi.fn();
		draw(run)
			.querySelector('.row')!
			.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));
		await pressShare();

		expect(run).toHaveBeenCalledOnce();
		expect(run.mock.calls[0][0]).toEqual(IDS);
	});
});
