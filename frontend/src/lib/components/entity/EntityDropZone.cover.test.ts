/* The offer of a page to take a link: up while the link is over it, gone once it has left. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import EntityDropZone from './EntityDropZone.svelte';

const mocks = vi.hoisted(() => ({ fetch: vi.fn() }));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/library/aimed-drop.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/aimed-drop.svelte')>()),
	fetchOnto: mocks.fetch
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

beforeEach(() => {
	drawn = mount(EntityDropZone, {
		target: document.body,
		props: { kind: 'tag', id: 't1', name: 'seagrass' }
	}) as Record<string, unknown>;
	flushSync();
});

function drag(type: string) {
	const event = new Event(type, { bubbles: true, cancelable: true });
	Object.defineProperty(event, 'dataTransfer', {
		value: { types: ['text/uri-list'], getData: () => 'https://example.com/a' }
	});
	window.dispatchEvent(event);
	flushSync();
	return document.querySelector('.overlay') !== null;
}

it('stays while the link crosses from one part of the page to the next', async () => {
	expect(drag('dragenter')).toBe(true);
	expect(drag('dragenter')).toBe(true);
	expect(drag('dragleave')).toBe(true);
	drag('dragleave');
	// It fades as it goes.
	await vi.waitFor(() => expect(document.querySelector('.overlay')).toBeNull());
});

it('takes nothing dropped after the link has left', () => {
	drag('dragenter');
	drag('dragleave');

	drag('drop');
	expect(mocks.fetch).not.toHaveBeenCalled();

	expect(drag('dragenter')).toBe(true);
	drag('drop');
	expect(mocks.fetch.mock.calls).toEqual([['https://example.com/a', 'tag', 't1', 'seagrass']]);
});
