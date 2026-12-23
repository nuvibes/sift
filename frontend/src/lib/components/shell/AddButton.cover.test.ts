/* A link held over Add and let go on it, and what the panel says to somebody who cannot add. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const who = vi.hoisted(() => ({ isAdmin: true }));
vi.mock('$lib/shell/session.svelte', () => ({ session: who }));
vi.mock('$lib/shell/clipboard', () => ({ canReadClipboard: () => true }));

import AddButton from './AddButton.svelte';
import { api } from '$lib/api/client';
import { capture } from '$lib/capture/capture.svelte';

const LINK = 'https://example.com/clip';

const get = vi.spyOn(api, 'get');
const handleDrop = vi.spyOn(capture, 'handleDrop');
const paste = vi.spyOn(capture, 'pasteFromClipboard');
const submitUrl = vi.spyOn(capture, 'submitUrl');

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	who.isAdmin = true;
	get.mockReset().mockResolvedValue({ folders: [], state: {} });
	handleDrop.mockReset().mockResolvedValue(undefined);
	paste.mockReset().mockResolvedValue(undefined);
	submitUrl.mockReset().mockResolvedValue(undefined);
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
});

function draw(): void {
	drawn = mount(AddButton, { target: document.body }) as Record<string, unknown>;
	flushSync();
}

const add = () => document.querySelector<HTMLElement>('.add')!;
const panel = () => document.querySelector<HTMLElement>('.popover-panel');
const taking = () => add().classList.contains('taking');

function hover(): void {
	add()
		.querySelector('button')
		?.dispatchEvent(new MouseEvent('pointerenter', { bubbles: false }));
	flushSync();
}

/** A drag carrying these kinds of thing, as the browser tells it. */
function drag(type: string, kinds: string[] | null): DragEvent {
	const event = new Event(type, { bubbles: true, cancelable: true }) as DragEvent;
	const dataTransfer =
		kinds === null ? null : { types: kinds, dropEffect: 'none', files: [], getData: () => LINK };
	Object.defineProperty(event, 'dataTransfer', { value: dataTransfer });
	add().dispatchEvent(event);
	flushSync();
	return event;
}

describe('a link from outside held over Add', () => {
	it.each(['dragenter', 'dragover'])('is offered a copy on %s, and the button shows it', (type) => {
		draw();
		const event = drag(type, ['text/uri-list']);
		expect(event.defaultPrevented, 'the browser would refuse the drop').toBe(true);
		expect(event.dataTransfer?.dropEffect).toBe('copy');
		expect(taking()).toBe(true);
	});

	it('stops being offered when it is carried away', () => {
		draw();
		drag('dragover', ['text/uri-list']);
		drag('dragleave', ['text/uri-list']);
		expect(taking()).toBe(false);
		expect(handleDrop).not.toHaveBeenCalled();
	});

	it('is fetched when it is let go there', () => {
		draw();
		drag('dragover', ['text/plain']);
		const event = drag('drop', ['text/plain']);
		expect(event.defaultPrevented, 'the browser would open the link').toBe(true);
		expect(handleDrop).toHaveBeenCalledExactlyOnceWith(event.dataTransfer);
		expect(taking()).toBe(false);
	});

	it.each([
		['a file', ['Files']],
		['nothing that can be read', null]
	])('leaves %s to the window', (_, kinds) => {
		draw();
		expect(drag('dragover', kinds).defaultPrevented).toBe(false);
		expect(taking()).toBe(false);
		expect(drag('drop', kinds).defaultPrevented).toBe(false);
		expect(handleDrop).not.toHaveBeenCalled();
	});
});

describe('adding from the panel', () => {
	it('fetches the link typed once Add is pressed, trimmed, and shuts', async () => {
		draw();
		hover();
		const form = panel()?.querySelector('form');
		const box = form?.querySelector('input');
		if (!form || !box) throw new Error('no box for a link');

		form.requestSubmit();
		flushSync();
		expect(submitUrl, 'an empty box was sent').not.toHaveBeenCalled();
		expect(panel()).not.toBeNull();

		box.value = `  ${LINK} `;
		box.dispatchEvent(new Event('input', { bubbles: true }));
		form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
		flushSync();
		expect(submitUrl).toHaveBeenCalledExactlyOnceWith(LINK, null);
		await vi.waitFor(() => {
			flushSync();
			expect(panel()).toBeNull();
		});
	});

	it('adds what is on the clipboard from the other half, without opening the panel', () => {
		draw();
		document.querySelector<HTMLButtonElement>('button[aria-label="Paste from clipboard"]')?.click();
		flushSync();
		expect(paste).toHaveBeenCalledExactlyOnceWith(null);
		expect(panel()).toBeNull();
	});
});

describe('somebody who is not an admin', () => {
	it('is told so, offered no way in, and no folder is asked for', () => {
		who.isAdmin = false;
		draw();
		hover();
		expect(panel()?.textContent?.trim()).toBe('Only an admin can add files.');
		expect(panel()?.querySelector('input, button')).toBeNull();
		expect(document.querySelector('button[aria-label="Paste from clipboard"]')).toBeNull();
		expect(get).not.toHaveBeenCalled();
	});
});
