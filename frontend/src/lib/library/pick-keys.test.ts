import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import libraryScreenSource from './LibraryScreen.svelte?raw';
import { Selection } from '$lib/components/common/selection.svelte';
import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
import { keystrokeIsUnanswered } from '$lib/shell/layers';
import { keepTextStill, pickKeys } from '$lib/library/pick-keys';

/* A pick of folders inside Settings, in a real DOM: Settings listens on the window and closes on an
 * Escape nobody answered, as `SettingsModal` does; the pick listens on the document. */

let settings: HTMLElement;
let rows: HTMLElement;
let row: HTMLElement;
let menu: HTMLElement;
let closed: number;
let selection: Selection;
let unhook: () => void;

const settingsHears = (event: KeyboardEvent) => {
	if (event.key === 'Escape' && keystrokeIsUnanswered(event)) closed += 1;
};

beforeEach(() => {
	closed = 0;
	settings = document.createElement('div');
	settings.setAttribute('role', 'dialog');
	rows = document.createElement('section');
	row = document.createElement('div');
	row.tabIndex = 0;
	rows.append(row);
	settings.append(rows);
	menu = document.createElement('div');
	menu.setAttribute('role', 'menu');
	const item = document.createElement('div');
	item.setAttribute('role', 'menuitem');
	menu.append(item);
	document.body.append(settings, menu);

	selection = new Selection();
	selection.toggle('a');
	selection.toggle('b');
	const keys = pickKeys(new TileGesture(selection, () => ['a', 'b']), () => rows);
	document.addEventListener('keydown', keys);
	window.addEventListener('keydown', settingsHears);
	unhook = () => {
		document.removeEventListener('keydown', keys);
		window.removeEventListener('keydown', settingsHears);
	};
});

afterEach(() => {
	unhook();
	settings.remove();
	menu.remove();
});

function escape(from: Element) {
	from.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })
	);
}

describe('Escape with folders picked inside Settings', () => {
	it('lets go of the pick and leaves Settings open; the next Escape closes Settings', () => {
		escape(row);
		expect(selection.count).toBe(0);
		expect(closed).toBe(0);
		escape(row);
		expect(closed).toBe(1);
	});

	it('over an open menu belongs to the menu, and the pick stays', () => {
		escape(menu.firstElementChild!);
		expect(selection.count).toBe(2);
	});
});

describe('a Shift press in the list', () => {
	it('does not stretch the text selection, and a plain press still can', () => {
		const shifted = new MouseEvent('mousedown', {
			shiftKey: true,
			bubbles: true,
			cancelable: true
		});
		rows.addEventListener('mousedown', keepTextStill);
		row.dispatchEvent(shifted);
		const plain = new MouseEvent('mousedown', { bubbles: true, cancelable: true });
		row.dispatchEvent(plain);
		rows.removeEventListener('mousedown', keepTextStill);
		expect(shifted.defaultPrevented).toBe(true);
		expect(plain.defaultPrevented).toBe(false);
	});
});

describe('the Folders screen', () => {
	it('hears the pick keys on the document, ahead of the window Settings listens on', async () => {
		expect(libraryScreenSource).toContain('<svelte:document onkeydown={letGo} />');
		expect(libraryScreenSource).not.toMatch(/<svelte:window onkeydown=\{letGo\}/);
	});
});
