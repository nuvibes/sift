/* The Folders pane while its folders are read: its own headings, and only the rows as blocks. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { session } from '$lib/shell/session.svelte';

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const never = vi.fn(() => new Promise(() => {}));
	return { ...real, api: { get: never, post: never, put: never, del: never } };
});
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));

const Screen = (await import('./LibraryScreen.svelte')).default;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.replaceChildren();
	session.viewer = undefined;
});

function open(role: string): string {
	session.viewer = { id: 'u1', username: 'one', role } as typeof session.viewer;
	drawn = mount(Screen, { target: document.body });
	flushSync();
	return document.body.textContent ?? '';
}

it('draws what the pane knows, with blocks where the folders will be', () => {
	const words = open('admin');
	expect(words).toContain('Add a folder');
	expect(words).toContain('Move finished files');
	expect(words).not.toContain('No folders yet');
	const region = document.querySelector('section[aria-label="Your folders"] [aria-busy="true"]');
	expect(region?.querySelectorAll('li.line')).toHaveLength(3);
});

it('offers a guest nothing to press while it is read', () => {
	expect(open('guest')).not.toContain('Add a folder');
});
