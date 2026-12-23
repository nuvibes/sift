/* What the whole window does with something held over it, and with it let go. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const now = vi.hoisted(() => ({ isAdmin: true, out: false }));
vi.mock('$lib/shell/session.svelte', () => ({ session: now }));
vi.mock('$lib/capture/copy-out', () => ({ draggingOut: () => now.out }));

import { capture } from '$lib/capture/capture.svelte';
import { forgetDragOrigin } from '$lib/components/common/drag-origin.svelte';
import { aimPageAt } from '$lib/components/entity/aimed-page.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import DropOverlay from './DropOverlay.svelte';

const handleDrop = vi.spyOn(capture, 'handleDrop');
const toast = vi.spyOn(toasts, 'show');

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	now.isAdmin = true;
	now.out = false;
	handleDrop.mockReset().mockResolvedValue(undefined);
	toast.mockReset().mockReturnValue(0);
	drawn = mount(DropOverlay, { target: document.body }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	aimPageAt(null);
	forgetDragOrigin();
	document.body.innerHTML = '';
});

function drag(type: string, kinds: string[] | null): DragEvent {
	const event = new Event(type, { bubbles: true, cancelable: true }) as DragEvent;
	Object.defineProperty(event, 'dataTransfer', { value: kinds && { types: kinds } });
	document.body.dispatchEvent(event);
	flushSync();
	return event;
}

const offered = () => document.querySelector('.overlay p')?.textContent ?? null;

/** The offer fades, so it is gone a moment after it is withdrawn. */
const gone = () =>
	vi.waitFor(() => {
		flushSync();
		expect(offered()).toBeNull();
	});

const LINK = ['text/uri-list', 'text/plain'];

describe('something let go over the window', () => {
	it('is added, and the browser does not open it in place of the page', () => {
		drag('dragenter', ['Files']);
		expect(offered()).toBe('Drop to add');
		expect(drag('dragover', ['Files']).defaultPrevented).toBe(true);

		const event = drag('drop', ['Files']);
		expect(event.defaultPrevented).toBe(true);
		expect(handleDrop).toHaveBeenCalledExactlyOnceWith(event.dataTransfer);
		expect(toast).not.toHaveBeenCalled();
	});

	it('is refused in words for somebody who may not add, and still not opened', () => {
		now.isAdmin = false;
		drag('dragenter', LINK);
		expect(offered()).toBe('Only an admin can add files to this library');
		expect(drag('drop', LINK).defaultPrevented).toBe(true);
		expect(toast).toHaveBeenCalledExactlyOnceWith('Only an admin can add files to this library');
		expect(handleDrop).not.toHaveBeenCalled();
	});

	it('is left alone where nothing was offered for it', () => {
		drag('dragenter', ['application/x-other']);
		expect(drag('dragover', ['application/x-other']).defaultPrevented).toBe(false);
		expect(drag('drop', ['application/x-other']).defaultPrevented).toBe(false);
		expect(handleDrop).not.toHaveBeenCalled();
	});

	it('adds nothing when it turns out to carry nothing', () => {
		drag('dragenter', ['Files']);
		expect(drag('drop', null).defaultPrevented).toBe(true);
		expect(handleDrop).not.toHaveBeenCalled();
	});
});

describe('a page about one thing', () => {
	beforeEach(() => aimPageAt({ kind: 'person', id: 'p1', name: 'Bryn Calloway' }));

	it('is left the link that is dropped on it', () => {
		drag('dragenter', LINK);
		expect(offered()).toBeNull();
		expect(drag('dragover', LINK).defaultPrevented).toBe(false);
		expect(drag('drop', LINK).defaultPrevented).toBe(false);
		expect(handleDrop).not.toHaveBeenCalled();
	});

	it('is not left a file, which is the window to add anywhere', () => {
		drag('dragenter', ['Files']);
		expect(offered()).toBe('Drop to add');
		drag('drop', ['Files']);
		expect(handleDrop).toHaveBeenCalledOnce();
	});
});

describe('a file on its way out of Sift', () => {
	it('may cross the window without being offered back or refused by the pointer', () => {
		now.out = true;
		drag('dragenter', ['Files']);
		expect(offered()).toBeNull();
		expect(drag('dragover', ['Files']).defaultPrevented).toBe(true);
		drag('drop', ['Files']);
		expect(handleDrop).not.toHaveBeenCalled();
	});
});

describe('the offer', () => {
	it('follows what is under the pointer while it moves', async () => {
		drag('dragenter', LINK);
		expect(offered()).toBe('Drop to add');
		aimPageAt({ kind: 'person', id: 'p1', name: 'Bryn Calloway' });
		drag('dragover', LINK);
		await gone();
		aimPageAt(null);
		drag('dragover', LINK);
		expect(offered()).toBe('Drop to add');
	});

	it('goes when the drag is given up outside the window', async () => {
		drag('dragenter', ['Files']);
		drag('dragenter', ['Files']);
		drag('dragend', ['Files']);
		await gone();
	});
});
