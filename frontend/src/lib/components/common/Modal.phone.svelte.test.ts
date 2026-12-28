/* A dialog at a phone's width: a sheet from the foot, which Back closes as Escape does. */
import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import { hasCloseWatcher, pressBack, watching } from '$lib/shell/close-watcher.fixtures';
import Modal from './Modal.svelte';
import source from './Modal.svelte?raw';
import page from '../../../app.html?raw';
import { phoneWidth } from './phone-width.svelte';

let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => {
	phoneWidth.yes = true;
	hasCloseWatcher();
});

afterEach(async () => {
	if (drawn) await unmount(drawn);
	drawn = undefined;
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

const holding = (html: string) => createRawSnippet(() => ({ render: () => html }));

function show(more: Record<string, unknown> = {}) {
	const onOpenChange = vi.fn();
	const props = reactiveProps({
		open: true,
		title: 'Add a folder',
		children: holding('<p><input class="name" /></p>'),
		onOpenChange,
		held: false,
		...more
	});
	drawn = mount(Modal, { target: document.body, props: props as never });
	flushSync();
	return { props, onOpenChange, sheet: document.querySelector<HTMLElement>('.sheet')! };
}

const close = () => document.querySelector<HTMLButtonElement>('button[aria-label="Close"]');
const settled = () => new Promise((done) => setTimeout(done, 20));

describe('a dialog on a phone', () => {
	it('stands on the foot, headed with its name, and closes by its Close', () => {
		const { props, sheet, onOpenChange } = show();
		expect(sheet.classList.contains('from-foot')).toBe(true);
		expect(words(sheet.querySelector('.menu-sheet-head'))).toBe('Add a folder');
		const title = document.getElementById(sheet.getAttribute('aria-labelledby')!);
		expect(words(title)).toBe('Add a folder');
		close()!.click();
		flushSync();
		expect(props.open).toBe(false);
		expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
	});

	it('is the card in the middle on a wide window, and a picture still fills a phone', () => {
		phoneWidth.yes = false;
		expect(show().sheet.classList.contains('from-foot')).toBe(false);
		expect(document.querySelector('.menu-sheet-head')).toBeNull();
		void unmount(drawn!);
		document.body.innerHTML = '';
		phoneWidth.yes = true;
		expect(show({ bleed: true }).sheet.classList.contains('from-foot')).toBe(false);
	});

	it('is closed by Back, whichever kind it is', async () => {
		const { props, onOpenChange } = show({ insistent: true });
		expect(pressBack()).toBe(true);
		await tick();
		expect(props.open).toBe(false);
		expect(onOpenChange).toHaveBeenCalledExactlyOnceWith(false);
		expect(watching()).toBe(0);
	});

	it('steps back on Back where it has a step to go back to', () => {
		const onback = vi.fn();
		const { props } = show({ onback });
		pressBack();
		expect(onback).toHaveBeenCalledOnce();
		expect(props.open).toBe(true);
	});

	it('takes Back and does nothing with it while held, and has no Close', async () => {
		const { props } = show({ held: true });
		expect(close()).toBeNull();
		expect(pressBack()).toBe(true);
		await tick();
		expect(props.open).toBe(true);
		expect(watching(), 'the next Back would leave the page').toBe(1);
	});

	it('is as wide as the window, over the keyboard, which the window makes room for', () => {
		expect(source).toMatch(
			/\.sheet\.from-foot \{\s*inset: auto 0 0;\s*translate: none;\s*inline-size: 100%;/
		);
		expect(page).toMatch(/name="viewport"[^>]*interactive-widget=resizes-content/);
	});
});

describe('where the focus lands on a phone', () => {
	const search = holding('<p><input type="search" /></p>');

	/* jsdom lays nothing out, so the library finds no box to focus: whether it was left to is read
	   off the event. */
	async function arrival(more: Record<string, unknown>): Promise<Event> {
		const heard = vi.fn();
		show({ onOpenAutoFocus: heard, ...more });
		await settled();
		expect(heard).toHaveBeenCalledOnce();
		return heard.mock.calls[0][0] as Event;
	}

	it('is left to the library for a form', async () => {
		expect((await arrival({})).defaultPrevented).toBe(false);
	});

	it('is the sheet and not a search box, whose keyboard would cover the list', async () => {
		expect((await arrival({ children: search })).defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(document.querySelector('.sheet'));
	});

	it('is left to the library over a search box on a wide window', async () => {
		phoneWidth.yes = false;
		expect((await arrival({ children: search })).defaultPrevented).toBe(false);
	});

	it('is where the caller put it', async () => {
		const { sheet } = show({
			children: holding('<p><input type="search" /><button class="here">Go</button></p>'),
			onOpenAutoFocus: (event: Event) => {
				event.preventDefault();
				document.querySelector<HTMLElement>('.here')!.focus();
			}
		});
		await settled();
		expect(document.activeElement).toBe(sheet.querySelector('.here'));
	});
});
