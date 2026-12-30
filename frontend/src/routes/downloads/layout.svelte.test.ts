/* Downloads by its address: an admin's screen, and for a guest the words that say so. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, mount, unmount } from 'svelte';
import { session } from '$lib/shell/session.svelte';
import { words } from '$lib/design/testing.svelte';
import Layout from './+layout.svelte';

const setUp = vi.fn();
const children = createRawSnippet(() => ({ render: () => '<p>the queue</p>', setup: setUp }));
let drawn: ReturnType<typeof mount> | undefined;

function draw(role: 'admin' | 'guest'): string {
	session.viewer = { id: 'u1', username: 'wren', role } as typeof session.viewer;
	drawn = mount(Layout, { target: document.body, props: { children } });
	return words(document.body);
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	document.body.innerHTML = '';
	session.viewer = undefined;
	setUp.mockClear();
});

it('sets the screen up for an admin', () => {
	expect(draw('admin')).toContain('the queue');
});

it('tells a guest whose it is, and never sets up the screen whose reads are refused', () => {
	expect(draw('guest')).toContain('Only an admin can use Downloads');
	expect(setUp).not.toHaveBeenCalled();
});
