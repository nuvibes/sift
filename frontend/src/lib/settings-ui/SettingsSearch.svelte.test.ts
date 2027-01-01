import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import SettingsSearch from './SettingsSearch.svelte';

let host: HTMLDivElement;
let component: Record<string, unknown> | null = null;

const props = $state<{ typed: string; landed?: string }>({ typed: '' });

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	props.typed = '';
	props.landed = undefined;
	component = mount(SettingsSearch, { target: host, props });
	flushSync();
});

afterEach(() => {
	if (component) unmount(component);
	component = null;
	host.remove();
});

function box(): HTMLInputElement {
	const input = host.querySelector('input');
	if (!input) throw new Error('no search box');
	return input;
}

function type(what: string) {
	box().value = what;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

it('starts the typed words where the section rows under it start theirs', () => {
	expect(box().classList.contains('row-inset')).toBe(true);
});

it('publishes what was typed, which is the whole of what it is for', () => {
	type('vpn');

	expect(props.typed).toBe('vpn');
});

it('clears on Escape, and does not let the press reach the panel behind it', () => {
	type('vpn');
	const escape = new KeyboardEvent('keydown', {
		key: 'Escape',
		bubbles: true,
		cancelable: true
	});
	box().dispatchEvent(escape);
	flushSync();

	expect(props.typed).toBe('');
	expect(escape.defaultPrevented, 'the panel behind would have closed too').toBe(true);
});

it('takes Ctrl-F while it exists, and puts the caret in itself', () => {
	const pressed = new KeyboardEvent('keydown', {
		key: 'f',
		ctrlKey: true,
		bubbles: true,
		cancelable: true
	});
	document.body.dispatchEvent(pressed);
	flushSync();

	expect(pressed.defaultPrevented, 'the library sheet would have opened over Settings').toBe(true);
	expect(document.activeElement).toBe(box());
});

it('selects what is already in it, so a second press replaces rather than appends', () => {
	type('vpn');
	document.body.dispatchEvent(
		new KeyboardEvent('keydown', { key: 'f', ctrlKey: true, bubbles: true, cancelable: true })
	);
	flushSync();

	expect([box().selectionStart, box().selectionEnd]).toEqual([0, 3]);
});

it('leaves Ctrl-F alone while somebody is typing into something', () => {
	const other = document.createElement('input');
	document.body.append(other);
	other.focus();

	const pressed = new KeyboardEvent('keydown', {
		key: 'f',
		ctrlKey: true,
		bubbles: true,
		cancelable: true
	});
	other.dispatchEvent(pressed);
	flushSync();

	expect(pressed.defaultPrevented).toBe(false);
	other.remove();
});

it('keeps its label reachable while keeping it off the screen', () => {
	expect(box().getAttribute('aria-label')).toBe('Search settings');
});

function cross(): HTMLButtonElement | null {
	return host.querySelector('button[aria-label="Clear the search"]');
}

it('shows no cross over an empty box, because there is nothing to take away', () => {
	expect(cross()).toBe(null);
});

it('is a real button, so the keyboard reaches it', () => {
	type('vpn');

	expect(cross()?.tagName).toBe('BUTTON');
	expect(cross()?.getAttribute('type')).toBe('button');
});

it('empties the box and hands the caret back', () => {
	type('vpn');
	cross()?.click();
	flushSync();

	expect(props.typed).toBe('');
	expect(document.activeElement, 'somebody clearing a search is about to type again').toBe(box());
});

it('draws ONE cross: the box its own, with no second copy laid over it from here', () => {
	type('vpn');

	expect(host.querySelectorAll('button')).toHaveLength(1);
});

it('lets Escape over an EMPTY box through to the panel, which closes', () => {
	const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
	box().dispatchEvent(escape);
	flushSync();

	expect(escape.defaultPrevented).toBe(false);
});

it('says where a pasted path went, and goes back to its own words after', async () => {
	props.landed = 'How often';
	flushSync();
	expect(box().placeholder).toBe('Opened How often');
	expect(host.querySelector('[aria-live]')?.textContent).toBe('Opened How often');
	expect(host.querySelector('.landed')).not.toBeNull();
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab' }));
	box().focus();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('[role="tooltip"]')?.textContent).toContain('Opened How often');
	});
	expect(box().hasAttribute('title')).toBe(false);

	props.landed = undefined;
	flushSync();
	expect(box().placeholder).toBe('Search settings');
	expect(host.querySelector('.landed')).toBeNull();
	expect(box().hasAttribute('title')).toBe(false);
});
