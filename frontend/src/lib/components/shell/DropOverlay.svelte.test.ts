import { afterEach, describe, expect, it, vi } from 'vitest';

import { forgetDragOrigin } from '$lib/components/common/drag-origin.svelte';
import { flushSync, mount, unmount } from 'svelte';
import DropOverlay from './DropOverlay.svelte';
import { session } from '$lib/shell/session.svelte';
import { ASSIGN_TYPE } from '$lib/components/common/drag-assign.svelte';

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const handleDrop = vi.fn();
vi.mock('$lib/capture/capture.svelte', () => ({
	capture: { handleDrop: (data: unknown) => handleDrop(data) }
}));

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	handleDrop.mockReset();
	forgetDragOrigin();
});

function render() {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(DropOverlay, { target: host });
	flushSync();
	return host;
}

function dragIn(types: string[], from: EventTarget = window) {
	const event = new Event('dragenter', { bubbles: true });
	Object.defineProperty(event, 'dataTransfer', { value: { types } });
	from.dispatchEvent(event);
	flushSync();
}

function leave(from: EventTarget = window) {
	from.dispatchEvent(new Event('dragleave', { bubbles: true }));
	flushSync();
}

function showing(): boolean {
	return host.querySelector('.overlay') !== null;
}

describe('what the window offers to take', () => {
	it('arms for files', () => {
		render();
		dragIn(['Files']);
		expect(showing()).toBe(true);
	});

	it('arms for a link dragged in from another tab', () => {
		render();
		dragIn(['text/uri-list', 'text/plain']);
		expect(showing()).toBe(true);
	});

	it('ignores a drag of the app own, whatever else it carries', () => {
		render();
		dragIn([ASSIGN_TYPE, 'text/uri-list', 'text/plain']);
		expect(showing()).toBe(false);
	});

	it('ignores a drag carrying nothing it can use', () => {
		render();
		dragIn(['application/x-something-else']);
		expect(showing()).toBe(false);
	});
});

describe('a drag that started in here, and one that only looked like it did', () => {
	function dragStarted(prevented: boolean) {
		const event = new Event('dragstart', { bubbles: true, cancelable: true });
		if (prevented) event.preventDefault();
		window.dispatchEvent(event);
		flushSync();
	}

	it('ignores a drag it started itself, even when the browser fills it with a link', () => {
		render();
		dragStarted(false);
		dragIn(['text/uri-list', 'text/plain']);
		expect(showing()).toBe(false);
	});

	it('is not deafened by a drag that was cancelled before it began', () => {
		render();
		dragStarted(true);
		dragIn(['Files']);
		expect(showing()).toBe(true);
	});
});

describe('a box on the page that takes its own drops', () => {
	function zone(takes = ''): HTMLElement {
		const box = document.createElement('div');
		box.setAttribute('data-drop-zone', takes);
		document.body.append(box);
		return box;
	}

	it('does not arm the window overlay', () => {
		render();
		const box = zone();
		dragIn(['Files'], box);
		expect(showing()).toBe(false);
		box.remove();
	});

	it('takes nothing from a drop that landed inside it', () => {
		render();
		const box = zone();
		dragIn(['Files']);
		expect(showing()).toBe(true);

		const dropped = new Event('drop', { bubbles: true });
		Object.defineProperty(dropped, 'dataTransfer', { value: { types: ['Files'], files: [] } });
		box.dispatchEvent(dropped);
		flushSync();

		expect(handleDrop).not.toHaveBeenCalled();

		box.remove();
		dragIn(['Files']);
		const onWindow = new Event('drop', { bubbles: true });
		Object.defineProperty(onWindow, 'dataTransfer', { value: { types: ['Files'], files: [] } });
		window.dispatchEvent(onWindow);
		flushSync();
		expect(handleDrop).toHaveBeenCalledTimes(1);
	});

	it('stands the window down for the drag it says it takes', () => {
		render();
		const box = zone('link');
		dragIn(['text/uri-list'], box);
		expect(showing()).toBe(false);
		box.remove();
	});

	it('and leaves the window armed for one it does not', () => {
		render();
		const box = zone('link');
		dragIn(['Files'], box);
		expect(showing()).toBe(true);
		box.remove();
	});

	it('comes back and STAYS when the pointer leaves a card', () => {
		render();
		const card = zone('link');

		dragIn(['text/uri-list']);
		expect(showing()).toBe(true);

		dragIn(['text/uri-list'], card);
		leave(window);

		dragIn(['text/uri-list']);
		leave(card);

		for (const _ of [1, 2, 3]) {
			dragIn(['text/uri-list']);
			leave(window);
		}

		const dropped = new Event('drop', { bubbles: true });
		Object.defineProperty(dropped, 'dataTransfer', { value: { types: ['text/uri-list'] } });
		window.dispatchEvent(dropped);
		flushSync();
		expect(handleDrop).toHaveBeenCalledTimes(1);
		card.remove();
	});

	it('stands down over a link zone for a drag carrying a link AND a file', () => {
		render();
		const card = zone('link');
		const both = ['Files', 'text/uri-list', 'text/plain'];

		dragIn(both, card);
		expect(showing()).toBe(false);

		const dropped = new Event('drop', { bubbles: true });
		Object.defineProperty(dropped, 'dataTransfer', { value: { types: both, files: [] } });
		card.dispatchEvent(dropped);
		flushSync();
		expect(handleDrop).not.toHaveBeenCalled();
		card.remove();
	});

	it('a zone that names nothing still takes everything', () => {
		render();
		const box = zone();
		dragIn(['text/uri-list'], box);
		expect(showing()).toBe(false);
		box.remove();
	});
});

describe('a guest dragging a link in', () => {
	it("is told from the first frame that adding is an admin's, never offered the drop", () => {
		const mocked = session as { isAdmin: boolean };
		mocked.isAdmin = false;
		try {
			render();
			dragIn(['text/uri-list']);
			expect(host.textContent).toContain('Only admins can add files to this library');
			expect(host.textContent).not.toContain('Drop to add');
		} finally {
			mocked.isAdmin = true;
		}
	});
});
