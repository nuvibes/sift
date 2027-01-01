import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import Probe from './ContextMenuItemProbe.test.svelte';
import DressingProbe from './ContextMenuDressingProbe.test.svelte';
import source from './ContextMenuItem.svelte?raw';

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

function takeDown() {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
}

function render() {
	takeDown();
	host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(Probe, { target: host, props: {} });
	flushSync();
}

afterEach(takeDown);

function words(row: Element): string {
	return (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
}

function rowsNamed(): string[] {
	return [...document.querySelectorAll('[role="menuitem"]')].map(words);
}

async function openTheMenu() {
	render();
	host.querySelector('button')?.click();
	await vi.waitFor(() => expect(rowsNamed()).toContain('Add to'), { timeout: 5000 });
}

function openTheFlyout() {
	const opener = theOpener();
	opener.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
	opener.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }));
	opener.click();
	flushSync();
}

function theOpener(): HTMLElement {
	const opener = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(row) => words(row) === 'Add to'
	);
	expect(opener, 'no row labelled "Add to"').toBeTruthy();
	return opener as HTMLElement;
}

async function openTheContextMenu(): Promise<void> {
	takeDown();
	host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(DressingProbe, { target: host, props: {} });
	flushSync();

	const trigger = host.querySelector('[data-context-menu-trigger]');
	expect(trigger, 'no right-click target').toBeTruthy();
	trigger?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true }));
	await vi.waitFor(() => expect(rowsNamed()).toContain('Add to'), { timeout: 5000 });
}

describe('the surface a menu tells its rows', () => {
	it('draws the flyout as a menu surface of its own, like the menu that opened it', async () => {
		await openTheContextMenu();
		openTheFlyout();

		let flyout: Element | null = null;
		await vi.waitFor(() => {
			flyout =
				[...document.querySelectorAll('.ui-menu')].find((menu) =>
					[...menu.querySelectorAll('[role="menuitem"]')].some((row) => words(row) === 'Collection')
				) ?? null;
			expect(flyout, 'the flyout never opened').toBeTruthy();
		}, 3000);

		expect((flyout as unknown as Element).classList.contains('ui-menu')).toBe(true);
	});
});

describe('a row that holds rows', () => {
	it('opens its flyout, and the rows in it are there to be picked', async () => {
		await openTheMenu();
		openTheFlyout();

		await vi.waitFor(
			() => expect(rowsNamed()).toEqual(expect.arrayContaining(['Collection', 'Photo Set'])),
			{ timeout: 3000 }
		);
	});

	it('draws that flyout OUTSIDE every scrolling region', async () => {
		await openTheMenu();
		openTheFlyout();

		let flyout: Element | null = null;
		await vi.waitFor(() => {
			flyout =
				[...document.querySelectorAll('.ui-menu')].find((menu) =>
					[...menu.querySelectorAll('[role="menuitem"]')].some((row) => words(row) === 'Collection')
				) ?? null;
			expect(flyout, 'the flyout never opened').toBeTruthy();
		}, 3000);

		expect((flyout as unknown as Element).closest('.scroll-root')).toBeNull();
	});
});

describe('a row whose label names a thing rather than an act', () => {
	it('is a checkbox, and says which way it is set', async () => {
		await openTheMenu();

		const boxes = [...document.querySelectorAll('[role="menuitemcheckbox"]')];
		const row = boxes.find((one) => words(one) === 'Compact rows');
		expect(row, 'the row with a state is not a checkbox').toBeTruthy();
		expect(row?.getAttribute('aria-checked')).toBe('false');

		expect(document.querySelector('[role="menuitem"]')?.getAttribute('aria-checked')).toBeNull();
	});

	it('flips on a press, and the menu stays open to show it', async () => {
		await openTheMenu();

		const row = [...document.querySelectorAll<HTMLElement>('[role="menuitemcheckbox"]')].find(
			(one) => words(one) === 'Compact rows'
		);
		row?.click();

		await vi.waitFor(() => {
			const again = [...document.querySelectorAll('[role="menuitemcheckbox"]')].find(
				(one) => words(one) === 'Compact rows'
			);
			expect(again, 'the menu closed on the press').toBeTruthy();
			expect(again?.getAttribute('aria-checked')).toBe('true');
		}, 3000);
	});
});

describe('the second line under a row', () => {
	const styles = source.slice(source.lastIndexOf('<style>'));

	it('takes no part in how wide the menu is', () => {
		const note = styles.slice(styles.indexOf('\t.note {'));
		expect(note.slice(0, note.indexOf('}'))).toContain('contain: inline-size;');
	});

	it('wraps at the width of the row, not of the label over it', () => {
		const said = styles.slice(styles.indexOf('\t.said {'));
		expect(said.slice(0, said.indexOf('}'))).toMatch(/flex: 1 1 auto;\s*min-inline-size: 0;/);
	});
});

describe('the row itself', () => {
	afterEach(removeStyles);

	it('is laid out as a menu row inside the menu it opens in', async () => {
		await openTheMenu();
		const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
			(one) => words(one) === 'Copy link'
		);
		applyStyles(source, row?.querySelector('.said'));

		expect(row?.classList.contains('item')).toBe(true);
		expect(getComputedStyle(row as HTMLElement).display).toBe('flex');
	});
});
