/* The screen for a server that does not answer: what happened, under the page's one heading, and
 * the press that tries again. */
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		url: new URL('http://localhost/browse'),
		route: { id: '/browse' },
		state: {},
		params: {}
	}
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	invalidateAll: vi.fn(),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn(),
	onNavigate: vi.fn()
}));

import Layout from './+layout.svelte';

afterEach(() => {
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

it("says Sift isn't answering in one page heading, and offers to try again", async () => {
	vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('no server')));
	const children = createRawSnippet(() => ({ render: () => '<div class="screen"></div>' }));
	const shell = mount(Layout, { target: document.body, props: { children } });
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('main')).not.toBeNull();
	});

	const headings = [...document.querySelectorAll('h1, h2, h3')];
	expect(headings.map((one) => [one.tagName, one.textContent?.trim()])).toEqual([
		['H1', "Sift isn't answering"]
	]);
	expect(document.querySelector('main')?.textContent).toContain("didn't respond");
	expect(document.querySelector('main button')?.textContent?.trim()).toBe('Try again');
	expect(document.querySelector('.screen')).toBeNull();
	void unmount(shell);
});
