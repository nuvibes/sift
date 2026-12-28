/* A link to one file: a plain press opens its panel over the screen, any other is the browser's. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ pushState: vi.fn() }));

vi.mock('$app/navigation', () => ({
	pushState: mocks.pushState,
	replaceState: vi.fn(),
	goto: vi.fn()
}));
vi.mock('$app/state', () => ({
	page: {
		state: {},
		route: { id: '/downloads' },
		url: new URL('http://localhost/downloads'),
		params: {}
	}
}));

import AssetLink from './AssetLink.svelte';

let drawn: Record<string, unknown>;

beforeEach(() => {
	mocks.pushState.mockClear();
	drawn = mount(AssetLink, {
		target: document.body,
		props: {
			id: 'a1',
			children: createRawSnippet(() => ({ render: () => '<b>harbour.mp4</b>' }))
		}
	});
	flushSync();
});

afterEach(() => {
	void unmount(drawn);
	document.body.innerHTML = '';
});

/** Press the filename, and say whether the browser was left to follow the link. */
function press(more: MouseEventInit = {}): boolean {
	const click = new MouseEvent('click', { bubbles: true, cancelable: true, ...more });
	let followed = false;
	const stay = (event: Event) => {
		followed = !event.defaultPrevented;
		event.preventDefault();
	};
	window.addEventListener('click', stay, { once: true });
	document.querySelector('a[href="/asset/a1"] b')!.dispatchEvent(click);
	return followed;
}

it("opens the file's panel over the screen it is on", () => {
	expect(press()).toBe(false);
	expect(mocks.pushState).toHaveBeenCalledOnce();
	expect(mocks.pushState.mock.calls[0]).toEqual([
		'/asset/a1',
		expect.objectContaining({ asset: 'a1' })
	]);
});

it('leaves a press for a new tab to the browser', () => {
	expect(press({ ctrlKey: true })).toBe(true);
	expect(mocks.pushState).not.toHaveBeenCalled();
});
