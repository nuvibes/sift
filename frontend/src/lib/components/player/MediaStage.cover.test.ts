/* A file dragged off the stage into another application, where the stage has one to give. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import MediaStage from './MediaStage.svelte';

const mocks = vi.hoisted(() => ({ dragOut: vi.fn() }));

vi.mock('$lib/capture/copy-out', () => ({ dragOut: mocks.dragOut }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

function drag(asset?: { id: string; filename: string }) {
	drawn = mount(MediaStage, {
		target: document.body,
		props: { media: createRawSnippet(() => ({ render: () => '<img alt="" />' })), asset }
	}) as Record<string, unknown>;
	flushSync();
	const event = new Event('dragstart', { bubbles: true, cancelable: true });
	document.querySelector('img')!.dispatchEvent(event);
	return event;
}

it('hands over the file it shows', () => {
	const asset = { id: 'a1', filename: 'reed.jpg' };

	const event = drag(asset);

	expect(mocks.dragOut.mock.calls).toEqual([[event, asset]]);
});

it('hands over nothing where it was told of no file', () => {
	drag();

	expect(mocks.dragOut).not.toHaveBeenCalled();
});
